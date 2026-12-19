# -*- coding: utf-8 -*-
"""Outbreak-context source registry.

`tier` describes what the source is, not how trustworthy a single item is:
  official_report  - NPPO official pest report (ISPM-17 style)
  official_alert   - curated alert / monthly reporting service
  regulatory       - trade/regulatory notification, not an outbreak report
  signal           - fast, often unconfirmed media/early-warning signal
  reference        - datasheet/reference layer, not an event feed

`access` describes what the ingestion layer can actually do:
  live       - adapter parses public pages/feeds
  link-only  - public landing page exists but no stable machine-readable feed
  manual     - login/anti-bot/subscription; catalogued for manual verification
"""

SOURCES = [
    dict(
        source_id="eppo_reporting", name="EPPO Reporting Service",
        tier="official_alert", access="live", method="html",
        homepage="https://gd.eppo.int/reporting/",
        license_note="EPPO copyright; store title/date/link and a short excerpt only.",
        update_note="Monthly issue; archive from 1974. Adapter reads the latest N issues.",
        adapter="eppo_reporting", lang="en",
    ),
    dict(
        source_id="eppo_alert", name="EPPO Alert List",
        tier="official_alert", access="live", method="html",
        homepage="https://www.eppo.int/ACTIVITIES/plant_quarantine/alert_list",
        license_note="EPPO copyright; link + short excerpt only.",
        update_note="Curated alert list, updated irregularly.",
        adapter="eppo_alert", lang="en",
    ),
    dict(
        source_id="ippc", name="IPPC Official Pest Reports",
        tier="official_report", access="live", method="html",
        homepage="https://www.ippc.int/en/countries/reportingsystem-summary/all/",
        license_note="Official NPPO reports; public pages. Check IPPC terms before redistribution.",
        update_note="Continuous, country-dependent; adapter samples a fixed country set.",
        adapter="ippc", lang="en",
    ),
    dict(
        source_id="nappo", name="NAPPO Phytosanitary Alert System",
        tier="official_report", access="live", method="html",
        homepage="https://www.pestalerts.org/",
        license_note="Official reports + emerging alerts; emerging alerts carry a NAPPO disclaimer.",
        update_note="Continuous; official table + emerging alert table on the homepage.",
        adapter="nappo", lang="en",
    ),
    dict(
        source_id="efsa", name="EFSA Plant Health Horizon Scanning",
        tier="official_alert", access="live", method="rss",
        homepage="https://www.efsa.europa.eu/en/topics/horizon-scanning-plant-pests",
        license_note="EFSA public content; check EFSA reuse policy.",
        update_note="RSS feed filtered for plant-health/pest items; newsletter is monthly.",
        adapter="efsa", lang="en",
    ),
    dict(
        source_id="promed", name="ProMED-mail",
        tier="signal", access="link-only", method="web",
        homepage="https://promedmail.org/",
        license_note="ISID copyright. Do not mirror full text; link + short excerpt only.",
        update_note="Daily signal feed; public search redirects to login, so no automated ingest.",
        adapter=None, lang="en",
    ),
    dict(
        source_id="eping", name="WTO ePing SPS/TBT Alerts",
        tier="regulatory", access="link-only", method="api",
        homepage="https://eping.wto.org/",
        license_note="WTO public SPS notifications; regulatory measures, not outbreak reports.",
        update_note=("Official REST API api.wto.org/eping/notifications/search "
                     "(free key from apiportal.wto.org). Flips to live when "
                     "--wto-key / WTO_API_KEY is set."),
        adapter="eping", lang="en",
    ),
    dict(
        source_id="europhyt", name="EUROPHYT / TRACES (EU)",
        tier="official_report", access="manual", method="web",
        homepage="https://food.ec.europa.eu/plants/plant-health-and-biosecurity/europhyt_en",
        license_note="EU system; underlying records partly restricted to NPPOs.",
        update_note="Public summary layer only; country-level records may require NPPO access.",
        adapter=None, lang="en",
    ),
    dict(
        source_id="aphis", name="USDA APHIS Plant Pests & Diseases",
        tier="official_report", access="link-only", method="web",
        homepage="https://www.aphis.usda.gov/plant-pests-diseases",
        license_note="US Government public information; check APHIS reuse policy.",
        update_note="Pest/disease pages and newsroom; no stable plant-pest alert RSS found.",
        adapter=None, lang="en",
    ),
    dict(
        source_id="cfia", name="CFIA Plant Health (Canada)",
        tier="official_report", access="link-only", method="web",
        homepage="https://inspection.canada.ca/en/plant-health",
        license_note="Government of Canada open information; check terms.",
        update_note="Invasive pests/plant health notices; no stable alert feed found.",
        adapter=None, lang="en",
    ),
    dict(
        source_id="uk_plant_health", name="UK Plant Health Portal",
        tier="official_report", access="manual", method="web",
        homepage="https://planthealthportal.defra.gov.uk/",
        license_note="UK government content; check terms.",
        update_note="Pest alerts and outbreak notices; site returns 403 to automated clients.",
        adapter=None, lang="en",
    ),
    dict(
        source_id="australia_daff", name="Australia DAFF Plant Pests",
        tier="official_report", access="manual", method="web",
        homepage="https://www.agriculture.gov.au/biosecurity-trade/pests-diseases-weeds/plant",
        license_note="Australian Government content; check terms.",
        update_note="Pest alerts/outbreak notices; automated access currently blocked.",
        adapter=None, lang="en",
    ),
    dict(
        source_id="nz_mpi", name="New Zealand MPI Biosecurity",
        tier="official_report", access="link-only", method="web",
        homepage="https://www.mpi.govt.nz/",
        license_note="NZ Government content; check terms.",
        update_note="Biosecurity alerts/media; no stable machine-readable feed found.",
        adapter=None, lang="en",
    ),
    dict(
        source_id="china_gacc", name="China GACC / MARA Plant Quarantine",
        tier="official_report", access="manual", method="web",
        homepage="https://www.customs.gov.cn/",
        license_note="Official Chinese notices; verify reuse terms.",
        update_note="GACC returns 412 to automated clients; monitor manually or via official email.",
        adapter=None, lang="zh",
    ),
    dict(
        source_id="cabi_isc", name="CABI Invasive Species Compendium",
        tier="reference", access="manual", method="web",
        homepage="https://www.cabidigitallibrary.org/product/qi",
        license_note="Subscription product; store metadata + link only, no bulk content.",
        update_note="Datasheets/distribution, not an event feed.",
        adapter=None, lang="en",
    ),
    dict(
        source_id="cabi_cpc", name="CABI Crop Protection Compendium",
        tier="reference", access="manual", method="web",
        homepage="https://www.cabidigitallibrary.org/product/qc",
        license_note="Subscription product; store metadata + link only, no bulk content.",
        update_note="Datasheets/distribution, not an event feed.",
        adapter=None, lang="en",
    ),
    dict(
        source_id="plantwise", name="CABI PlantwisePlus Knowledge Bank",
        tier="reference", access="link-only", method="web",
        homepage="https://www.cabi.org/plantwiseplus/",
        license_note="Open fact sheets; check CABI terms.",
        update_note="Diagnosis/management factsheets, not an outbreak feed.",
        adapter=None, lang="en",
    ),
]

SOURCES_BY_ID = {s["source_id"]: s for s in SOURCES}
