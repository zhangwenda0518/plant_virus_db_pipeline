import { designLAMP, calcTm, calcHairpinDG, calcHeteroDimerDG } from "../primd/src/index.ts";
import { readFileSync, writeFileSync } from "fs";

// Read TMV test sequence
const fasta = readFileSync(
  "D:/桌面/C-host_classify/plant_virus_db_pipeline/src/tools/virus_primer/test_tmv.fa",
  "utf8"
);
const lines = fasta.trim().split("\n");
const seq = lines
  .filter((l) => !l.startsWith(">"))
  .join("")
  .replace(/\s/g, "")
  .toUpperCase();

console.log(`Template: ${seq.length}bp`);

// Try multiple region windows across the sequence
const results = [];
const winSize = 200;
const step = 50;

for (let start = 0; start + winSize <= seq.length; start += step) {
  const regionStart = start;
  const regionEnd = start + winSize;
  try {
    const result = designLAMP(seq, regionStart, regionEnd, {
      outerTmRange: [50, 65],
      innerTmRange: [52, 65],
      loopTmRange: [54, 68],
      designLoops: true,
      numReturn: 2,
      monoConc: 0.05,
      mgConc: 0.008,
      dntpConc: 0.0008,
    });
    if (result.sets.length > 0) {
      for (const s of result.sets) {
        results.push({ ...s, _regionStart: regionStart, _regionEnd: regionEnd });
      }
    }
  } catch (e) {
    // skip
  }
}

console.log(`\nFound ${results.length} primer sets across ${Math.floor(seq.length/step)} windows`);

// Sort by simplest heuristic: preference sets with LoopF+LoopB
results.sort((a, b) => {
  const aLoop = (a.LoopF ? 1 : 0) + (a.LoopB ? 1 : 0);
  const bLoop = (b.LoopF ? 1 : 0) + (b.LoopB ? 1 : 0);
  return bLoop - aLoop || a.penalty - b.penalty;
});

// Print top 5
console.log("\n=== TOP 5 SETS (primd) ===\n");
for (let i = 0; i < Math.min(5, results.length); i++) {
  const s = results[i];
  console.log(`${i + 1}. Penalty=${s.penalty.toFixed(2)}  Region=${s._regionStart}-${s._regionEnd}`);
  console.log(`   F3:  ${s.F3.seq} Tm=${s.F3.tm.toFixed(1)}`);
  console.log(`   B3:  ${s.B3.seq} Tm=${s.B3.tm.toFixed(1)}`);
  console.log(`   FIP: ${s.FIP.seq}`);
  console.log(`   BIP: ${s.BIP.seq}`);
  if (s.LoopF) console.log(`   LF:  ${s.LoopF.seq} Tm=${s.LoopF.tm.toFixed(1)}`);
  if (s.LoopB) console.log(`   LB:  ${s.LoopB.seq} Tm=${s.LoopB.tm.toFixed(1)}`);
  console.log();
}

// Save JSON
writeFileSync(
  "D:/桌面/C-host_classify/plant_virus_db_pipeline/src/tools/virus_primer/lamp_tools/output/tmv_primd.json",
  JSON.stringify(results.slice(0, 10), null, 2)
);
console.log(`Saved top 10 sets to tmv_primd.json`);
