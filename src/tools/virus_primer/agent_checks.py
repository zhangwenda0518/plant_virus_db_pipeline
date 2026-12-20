"""Fixed, read-only PVDP project checks. No external tool commands or user-supplied URLs."""

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.request import urlopen

from agent_runtime import pvdp_reference as reference

KINDS = ("literature", "citations", "replay", "versions", "project")
PAPERS = ("literature.papers", "literature.curated")
ALLOWED = frozenset(PAPERS + ("reference.names", "taxonomy.species"))
FIELDS = (
    "table",
    "selected",
    "valid",
    "distinct",
    "missing",
    "duplicates",
    "denominator",
    "valid_pct",
)
MAX_DETAILS = 60
MAX_IDENTIFIERS = 50000


def catalog():
    with urlopen("http://127.0.0.1:5010/api/v1/", timeout=6) as response:
        return json.load(response)


def metadata(text):
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def clean_doi(value):
    return re.sub(
        r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)",
        "",
        str(value or "").strip(),
        flags=re.I,
    ).casefold()


def identifiers(text):
    # Only inspect answer text, not the prompt or hidden reasoning. A Chinese
    # character next to PMID is not a word boundary in Python's Unicode regexes.
    text = re.sub(
        r"<(think|thinking|reasoning)>.*?(?:</\1>|$)", "", text, flags=re.I | re.S
    )
    pmids = set(
        re.findall(
            r"(?i)(?:(?<![a-z0-9_])PMID[\s*：:#]*|pubmed\.ncbi\.nlm\.nih\.gov/)([0-9]{1,9})(?![0-9])",
            text,
        )
    )
    dois = set()
    for match in re.findall(r"(?i)(?<![0-9])10\.\d{4,9}/[-._;()/:a-z0-9]+", text):
        doi = match.rstrip(".,;:")
        extra = max(0, doi.count(")") - doi.count("("))
        if extra:
            doi = doi[: len(doi) - min(extra, len(doi) - len(doi.rstrip(")")))]
        if not doi.endswith("/"):
            dois.add(doi.casefold())
    return pmids, dois


def check_arithmetic(report):
    rows = report["results"]
    for r in rows:
        den = (
            r["table"]
            if report["recipe"].get("denominator") == "table"
            else r["selected"]
        )
        if not (
            r["denominator"] == den
            and r["valid_pct"] == (round(100 * r["valid"] / den, 4) if den else None)
            and r["table"] >= r["selected"] >= r["valid"] >= r["distinct"] >= 0
            and r["selected"] == r["valid"] + r["missing"]
            and r["valid"] == r["distinct"] + r["duplicates"]
        ):
            raise ValueError("inconsistent totals")
    if len(rows) == 2 and (
        min(report["shared"], report["left_only"], report["right_only"]) < 0
        or report["shared"] + report["left_only"] != rows[0]["distinct"]
        or report["shared"] + report["right_only"] != rows[1]["distinct"]
    ):
        raise ValueError("inconsistent intersection")


class ProjectChecks:
    """One job at a time. Each job has a fresh version cache, not the server-wide LRU."""

    def __init__(self, store, job, progress, root=None, load_catalog=catalog):
        self.store = store
        self.scope = (job["owner"], job["project"])
        self.root = Path(
            root or Path(reference.__file__).resolve().parents[1] / "cache"
        )
        self.progress = progress
        self.load_catalog = load_catalog
        self._catalog = None
        self._counts = {}
        self._studies = {}

    @property
    def schema(self):
        if self._catalog is None:
            doc = self.load_catalog()
            self._catalog = {
                "modules": {
                    k: {
                        "datasets": [
                            r
                            for r in group["datasets"]
                            if r["endpoint"].split("/api/v1/")[-1].replace("/", ".")
                            in ALLOWED
                        ]
                    }
                    for k, group in doc["modules"].items()
                }
            }
        return self._catalog

    def full(self, name):
        if name not in ALLOWED:
            raise ValueError("unknown dataset")
        if name not in self._counts:
            for group in self.schema["modules"].values():
                for record in group["datasets"]:
                    if (
                        record["endpoint"].split("/api/v1/")[-1].replace("/", ".")
                        == name
                    ):
                        result = reference.full_counts(record, self.root)
                        if result and result.get("consistent") is not False:
                            self._counts[name] = result
        if name not in self._counts:
            raise OSError("counts unavailable")
        return self._counts[name]

    def compute(self, recipe):
        if not isinstance(recipe, dict) or recipe.get("dataset") not in ALLOWED:
            raise ValueError("unsupported recipe")
        if set(recipe) - {
            "rule",
            "dataset",
            "keys",
            "denominator",
            "filters",
            "compare",
        }:
            raise ValueError("unexpected parameter")
        if recipe.get("compare") and (
            recipe.get("dataset") not in PAPERS or recipe["compare"] not in PAPERS
        ):
            raise ValueError("unsupported comparison")
        key = json.dumps(recipe, sort_keys=True)
        if key not in self._studies:
            result = reference.structured_counts(self.schema, recipe, self.root)
            check_arithmetic(result)
            for row in result["results"]:
                record = next(
                    r
                    for group in self.schema["modules"].values()
                    for r in group["datasets"]
                    if r["endpoint"].split("/api/v1/")[-1].replace("/", ".")
                    == row["dataset"]
                )
                if record.get("count") is not None and record["count"] != row["table"]:
                    raise OSError("catalog differs from local dataset")
            if len(self._studies) >= 128:
                self._studies.pop(next(iter(self._studies)))
            self._studies[key] = result
        return self._studies[key]

    def literature(self, year):
        self.progress(10, "catalog")
        recipe = dict(
            dataset=PAPERS[0],
            compare=PAPERS[1],
            rule="trim-v1",
            keys=["pmid"],
            denominator="selected",
            filters={"year": str(year)} if year else {},
        )
        saved = self.compute(recipe)
        result = dict(saved, results=[dict(r) for r in saved["results"]])
        self.progress(76, "denominator")
        for r in result["results"]:
            r["completeness_pct"] = r["valid_pct"]
        n = result["results"][0]["distinct"]
        result.update(
            union=result["shared"] + result["left_only"] + result["right_only"],
            coverage_pct=round(100 * result["shared"] / n, 4) if n else None,
            coverage_denominator=n,
            unit="distinct nonblank PMID, not independent studies",
        )
        return result

    def _messages(self, column):
        # Keep one read snapshot. Don't retain every answer or its full card data
        # in RAM for the duration of a project-wide replay.
        if column not in ("m.content", "m.meta_json"):
            raise ValueError("unknown field")
        scope = """ FROM agent_messages m
            JOIN agent_conversations c ON m.conversation_id=c.id AND m.owner_key=c.owner_key
            WHERE m.owner_key=? AND c.project_id=? AND c.archived=0 AND m.role='assistant'"""
        with closing(self.store._connect()) as db:
            db.execute("BEGIN")
            total = db.execute("SELECT count(*)" + scope, self.scope).fetchone()[0]
            for row in db.execute(
                "SELECT m.id, " + column + scope + " ORDER BY m.id DESC", self.scope
            ):
                yield row, total

    def citations(self):
        self.progress(8, "citations")
        pmids, dois, scanned, cited = set(), set(), 0, 0
        incomplete = False
        for row, total in self._messages("m.content"):
            p, d = identifiers(row["content"])
            if (
                len(pmids) + len(dois) + len(p - pmids) + len(d - dois)
                > MAX_IDENTIFIERS
            ):
                incomplete = True
                break
            pmids.update(p)
            dois.update(d)
            scanned += 1
            cited += bool(p or d)
            if scanned % 100 == 0:
                self.progress(8 + int(14 * scanned / total), "citations")
        report = dict(
            answers=scanned,
            incomplete=incomplete,
            identifier_limit=MAX_IDENTIFIERS,
            with_ids=cited,
            pmids=len(pmids),
            dois=len(dois),
            matched_pmids=0,
            matched_dois=0,
            unresolved_pmids=[],
            unresolved_dois=[],
            tables=[],
            scope="Identifier presence in PVDP only; no claim or full-text verification.",
        )
        if not pmids and not dois:
            return report
        hits_p, hits_d = set(), set()
        stamps = {}
        for i, name in enumerate(PAPERS):
            self.progress(25 + i * 35, "lookup")
            path = self.root / ("ds_" + name + ".db")
            st = path.stat()
            stamps[path] = (st.st_ino, st.st_size, st.st_mtime_ns)
            found_p, found_d = set(), set()
            with closing(
                sqlite3.connect(
                    path.resolve().as_uri() + "?mode=ro", uri=True, timeout=4
                )
            ) as db:
                for j, (p, d) in enumerate(db.execute("SELECT pmid,doi FROM t")):
                    p = str(p or "").strip()
                    d = clean_doi(d)
                    if p in pmids:
                        found_p.add(p)
                    if d in dois:
                        found_d.add(d)
                    if j and j % 10000 == 0:
                        self.progress(30 + i * 35, "lookup")
            hits_p.update(found_p)
            hits_d.update(found_d)
            report["tables"].append(
                dict(
                    dataset=name,
                    pmids=len(found_p),
                    dois=len(found_d),
                    cache_version="%x-%x" % (st.st_mtime_ns, st.st_size),
                )
            )
        for path, stamp in stamps.items():
            st = path.stat()
            if stamp != (st.st_ino, st.st_size, st.st_mtime_ns):
                raise OSError("source changed")
        report.update(
            matched_pmids=len(hits_p),
            matched_dois=len(hits_d),
            unresolved_pmids=sorted(pmids - hits_p)[:MAX_DETAILS],
            unresolved_dois=[s[:160] for s in sorted(dois - hits_d)[:MAX_DETAILS]],
            omitted=max(0, len(pmids - hits_p) - MAX_DETAILS)
            + max(0, len(dois - hits_d) - MAX_DETAILS),
        )
        return report

    def _compare(self, ref, rows):
        baseline = ref.get("full_counts")
        edits = []
        if ref.get("recipe"):
            fresh = self.compute(ref["recipe"])
            if not isinstance(rows, list) or len(rows) != len(fresh["results"]):
                raise ValueError("missing source rows")
            pairs = [
                (old, new, FIELDS + ("cache_version",))
                for old, new in zip(rows, fresh["results"])
            ]
            if "shared" in fresh:
                pairs.append((ref, fresh, ("shared", "left_only", "right_only")))
        elif isinstance(baseline, dict) and baseline.get("dataset") in ALLOWED:
            pairs = [
                (
                    baseline,
                    self.full(baseline["dataset"]),
                    (
                        "rows",
                        "key",
                        "distinct",
                        "missing",
                        "duplicates",
                        "cache_version",
                    ),
                )
            ]
        else:
            raise ValueError("no verified baseline")
        for old, new, fields in pairs:
            if (
                not isinstance(old, dict)
                or old.get("dataset") != new.get("dataset")
                or any(k not in old for k in fields)
            ):
                raise ValueError("incomplete baseline")
            for k in fields:
                if old[k] != new[k]:
                    edits.append(
                        dict(
                            dataset=new.get("dataset"),
                            field=k,
                            previous=str(old[k])[:80],
                            current=str(new[k])[:80],
                        )
                    )
        return edits

    def replay(self):
        self.progress(5, "baselines")
        details = []
        skipped = baselines = changed = unknown = version_only = 0
        for i, (row, total) in enumerate(self._messages("m.meta_json")):
            self.progress(6 + int(89 * i / total), "recompute")
            cards = metadata(row["meta_json"]).get("presentation")
            if not isinstance(cards, list):
                continue
            for card in cards:
                if not isinstance(card, dict) or card.get("tool") != "pvdp_dictionary":
                    continue
                ref = card.get("reference")
                if not isinstance(ref, dict) or not (
                    ref.get("recipe") or ref.get("full_counts")
                ):
                    continue
                name = str(card.get("dataset"))
                if name not in ALLOWED:
                    skipped += 1
                    continue
                baselines += 1
                try:
                    source = ref.get("recipe") or ref["full_counts"]
                    if source.get("dataset") != name:
                        raise ValueError("dataset differs from card")
                    edits = self._compare(ref, card.get("rows"))
                    if not edits:
                        continue
                    if all(e["field"] == "cache_version" for e in edits):
                        state = "version"
                        version_only += 1
                    else:
                        state = "changed"
                        changed += 1
                except (ValueError, KeyError, TypeError, AttributeError):
                    state = "incomplete"
                    edits = []
                    unknown += 1
                if len(details) < MAX_DETAILS:
                    details.append(
                        dict(
                            message=row["id"], dataset=name, state=state, changes=edits
                        )
                    )
        return dict(
            baselines=baselines,
            unchanged=baselines - changed - unknown - version_only,
            changed=changed,
            version_only=version_only,
            incomplete=unknown,
            skipped=skipped,
            details=details,
            omitted=changed + version_only + unknown - len(details),
        )

    def versions(self):
        # A project check never reads uploaded bodies or replaces the saved baseline.
        self.progress(5, "snapshots")
        with closing(self.store._connect()) as db:
            rows = []
            if "snapshot" in {
                r[1] for r in db.execute("PRAGMA table_info(agent_artifacts)")
            }:
                rows = db.execute(
                    """SELECT id,version,snapshot FROM agent_artifacts
                    WHERE owner_key=? AND project_id=? AND deleted=0 ORDER BY created DESC""",
                    self.scope,
                ).fetchall()
        values = {}
        details = []
        changed = unknown = mixed = 0
        for i, row in enumerate(rows):
            self.progress(10 + int(85 * i / len(rows)), "compare_versions")
            refs = metadata(row["snapshot"])
            changed_keys = []
            unavailable = False
            for key, old in refs.items():
                if key not in ALLOWED and key != "dashboard":
                    unavailable = True
                    continue
                if key not in values:
                    try:
                        if key == "dashboard":
                            with urlopen(
                                "http://127.0.0.1:5010/api/v1/stats/dashboard",
                                timeout=6,
                            ) as response:
                                values[key] = (json.load(response)["generated_at"],)
                        else:
                            counts = self.full(key)
                            values[key] = (
                                counts["cache_version"],
                                ":".join(
                                    "" if counts[k] is None else str(counts[k])
                                    for k in (
                                        "cache_version",
                                        "rows",
                                        "distinct",
                                        "missing",
                                    )
                                ),
                            )
                    except (OSError, ValueError, KeyError, sqlite3.Error):
                        values[key] = ()
                if not values[key]:
                    unavailable = True
                elif old not in values[key]:
                    changed_keys.append(key)
            if changed_keys:
                mixed += bool(unavailable)
                state = "changed"
                changed += 1
            elif not refs or unavailable:
                state = "unavailable"
                unknown += 1
            else:
                continue
            if len(details) < MAX_DETAILS:
                details.append(
                    dict(
                        file=row["id"],
                        version=row["version"],
                        state=state,
                        datasets=changed_keys,
                        missing_sources=unavailable,
                    )
                )
        return dict(
            files=len(rows),
            unchanged=len(rows) - changed - unknown,
            changed=changed,
            unavailable=unknown,
            incomplete=mixed,
            details=details,
            omitted=changed + unknown - len(details),
        )

    def run(self, kind, year=None):
        if kind not in KINDS:
            raise ValueError("not an audit kind")
        steps = {
            "literature": lambda: self.literature(year),
            "citations": self.citations,
            "replay": self.replay,
            "versions": self.versions,
        }
        selected = list(steps) if kind == "project" else [kind]
        progress = self.progress
        report = {"year": year, "sections": {}, "incomplete": []}
        for index, name in enumerate(selected):
            self.progress = lambda pct, phase: progress(
                (index * 100 + pct) // len(selected), phase
            )
            try:
                section = steps[name]()
                report["sections"][name] = section
                if section.get("incomplete") or section.get("unavailable"):
                    report["incomplete"].append(name)
            except TimeoutError:
                raise
            except (OSError, ValueError, KeyError, sqlite3.Error):
                if len(selected) == 1:
                    raise
                report["incomplete"].append(name)
        self.progress = progress
        progress(99, "finalizing")
        if not report["sections"]:
            raise OSError("sources unavailable")
        return report
