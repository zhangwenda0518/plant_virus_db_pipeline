"""Offline regression fixtures: text only, no app, no requests."""
import unittest
from unittest.mock import patch
from check_copy import PAGES, READER, EDITION, assess, local


class VisitorCopy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch('requests.get', side_effect=AssertionError('Unexpected network call')):
            cls.blobs={p:local(p) for p in PAGES}

    def test_scope(self):
        result=assess(self.blobs)
        self.assertEqual(result['copy_status'],'MATCH')
        self.assertEqual(result['runtime'],'NOT TESTED')
        self.assertEqual(result['editorial_approval'],'NOT ASSESSED')
        self.assertEqual(result['required_contact_fields'],4)
        self.assertEqual(result['explained_fields'],4)

    def test_reader_absent(self):
        result=assess({**self.blobs,READER:None})
        self.assertEqual(result['copy_status'],'MATCH')
        self.assertEqual(result['reader'],{'linked_directly':False,'inline_fallback':True,'matching_edition':False})
        self.assertTrue(result['notes'])

    def test_hard_link_not_ok(self):
        changed=dict(self.blobs)
        changed['/help/']+=b'<a href="/help/literature-check.html">Reader</a>'
        for blob in (None, b'<html>Not found</html>', self.blobs[READER].replace(EDITION.encode(),b'0'*64)):
            with self.subTest(response_length=len(blob or b'')):
                result=assess({**changed,READER:blob})
                self.assertEqual(result['copy_status'],'HOLD')
                self.assertIn('help: reader linked but missing or wrong edition',result['holds'])

    def test_one_multilingual_notice_is_one_issue(self):
        path='/tools/evolution/'
        same='<p data-i18n="Guest jobs are public|访客任务公开">Guest jobs are public</p>'.encode()
        result=assess({**self.blobs,path:self.blobs[path]+same+same})
        self.assertEqual(result['legacy_public_statements'],2)
        self.assertEqual(result['copy_status'],'HOLD')

    def test_core_email_is_not_contact_email(self):
        for path in ('/analyze/','/tools/evolution/','/examples/'):
            with self.subTest(path=path):
                result=assess({**self.blobs,path:self.blobs[path]+b'<input type="email" required>'})
                self.assertEqual(result['copy_status'],'HOLD')
                self.assertIn('required email in a core document',result['holds'])
        path='/ncbisub/'
        result=assess({**self.blobs,path:self.blobs[path].replace(b'aria-describedby=',b'data-other=')})
        self.assertEqual(result['copy_status'],'HOLD')
        self.assertEqual(result['explained_fields'],0)

    def test_no_directory_links_in_translation(self):
        path='/help/api.html'
        translated=b'<div data-i18n-html="&lt;a href=&quot;/data/&quot;&gt;legacy&lt;/a&gt;"></div>'
        result=assess({**self.blobs,path:self.blobs[path]+translated})
        self.assertIn('API help: download or directory link',result['holds'])
        self.assertEqual(result['copy_status'],'HOLD')


if __name__=='__main__':unittest.main()

