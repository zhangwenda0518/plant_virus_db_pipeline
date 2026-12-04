# -*- coding: utf-8 -*-
"""Fetch GenBank flat files for given accessions into genome_annotations/<Species>/."""
import io, os, sys, urllib.request, time

def fetch(acc):
    url = ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
           "?db=nuccore&id=%s&rettype=gb&retmode=text" % acc)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return r.read().decode('utf-8', 'replace')
        except Exception as e:
            print('retry', acc, e)
            time.sleep(2)
    return ''

def main(root, jobs):
    for species, accs in jobs:
        d = os.path.join(root, species)
        os.makedirs(d, exist_ok=True)
        for acc in accs:
            text = fetch(acc)
            if not text or 'LOCUS' not in text:
                print('FAIL', species, acc)
                continue
            out = os.path.join(d, acc + '.gb')
            io.open(out, 'w', encoding='utf-8', newline='\n').write(text)
            print('OK', out, len(text))

if __name__ == '__main__':
    root = sys.argv[1]
    jobs = [
        ('Orthotospovirus tomatomaculae', ['NC_002050', 'NC_002051', 'NC_002052']),
        ('Tobamovirus tabaci', ['NC_001367']),
    ]
    main(root, jobs)
