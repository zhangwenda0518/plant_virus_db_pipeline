"""Review crop terminology only. No spatial joins or raster inputs."""
import csv
from pathlib import Path
from collections import Counter

out = Path(__file__).resolve().parents[3] / 'data/out/distribution'
# Analyst-curated common-name candidates, not author-verified taxonomic identities.
groups = {
    '两套均有同名作物': {
        'Solanum tuberosum':'Potato', 'Manihot esculenta':'Cassava',
        'Zea mays':'Maize', 'Glycine max':'Soybean / Soyabean',
        'Saccharum officinarum':'Sugarcane', 'Triticum aestivum':'Summer wheat / Winter wheat',
        'Oryza sativa':'Rice',
    },
    '新增候选': {
        'Phalaris arundinacea':'Reed canary grass', 'Hordeum vulgare':'Barley',
        'Arachis hypogaea':'Groundnut', 'Elaeis guineensis':'Oilpalm',
        'Panicum virgatum':'Switchgrass', 'Secale cereale':'Rye',
        'Helianthus annuus':'Sunflower', 'Sorghum bicolor':'Sorghum',
        'Brassica napus':'Rapeseed', 'Beta vulgaris':'Sugarbeet',
    },
    '类别宽泛待核': {
        'Panicum sumatrense':'Millet','Panicum miliaceum':'Millet',
        'Setaria italica':'Millet','Oryza glaberrima':'Rice',
    },
}
lookup={k:(status,v) for status,items in groups.items() for k,v in items.items()}
with (out/'plant_response.tsv').open(encoding='utf-8-sig') as f:
    names=[r['plant_name'].strip() for r in csv.DictReader(f,delimiter='\t')]
rows=sorted((name,*lookup.get(name,('本次未判定',''))) for name in names)
dest=out/'crop-name-review.csv'
tmp=dest.with_suffix('.csv.tmp')
with tmp.open('w',encoding='utf-8-sig',newline='') as f:
    writer=csv.writer(f)
    writer.writerow(['植物名','Zabel 类别初筛（非物种确认）','作物通名'])
    writer.writerows(rows)
tmp.replace(dest)
print(len(rows),len(set(names)),Counter(r[1] for r in rows))
