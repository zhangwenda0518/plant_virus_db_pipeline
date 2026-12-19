import sqlite3
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone
import public_clients as clients
import public_usage as usage


class Public(unittest.TestCase):
    def test_connector_names(self):
        data={k:(clients.ROOT/'src/web/site'/k).read_bytes() for k in clients.PATHS}
        self.assertEqual(clients.analyse(data)['tool_count'],13)
        for a,b in [(b'13 tools',b'15 tools'),(b'<code>api_catalog</code>',b'<code>suggest</code>')]:
            with self.assertRaises(ValueError):
                clients.analyse({**data,'help/api.html':data['help/api.html'].replace(a,b)})

    def test_counts_only(self):
        now=datetime(2026,12,18,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'job.db'
            self.assertFalse(usage.aggregate(p,now)['available'])
            db=sqlite3.connect(p)
            db.execute('CREATE TABLE jobs(status TEXT, created REAL, title TEXT)')
            db.executemany('INSERT INTO jobs VALUES (?,?,?)', [(s,now.timestamp()-dt,'private value')
                for s,dt in [('done',0),('queued',604800),('cancelled',1),('failed',2)]])
            db.commit();db.close()
            result=usage.aggregate(p,now)
            self.assertEqual(result['totals'],dict(all=4,done=1,active=1,error=1,other=1))
            self.assertEqual(result['last7']['total'],[0,0,0,0,0,2,1])
            self.assertNotIn('private value',str(result))

    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'statistics.json';p.write_bytes(b'{"schema":"other"}')
            with self.assertRaises(ValueError):usage.write_snapshot(p,dict(schema='pvdp.public-statistics/1'))
            self.assertEqual(p.read_bytes(),b'{"schema":"other"}')

if __name__=='__main__':unittest.main()
