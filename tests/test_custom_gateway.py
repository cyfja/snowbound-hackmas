import unittest
from agent import GithubConnector

class CustomGatewayTests(unittest.TestCase):
    def test_custom_api_gateway_reads_exact_repo(self):
        collected=[]
        root='http://sprite.internal/v1/gateway/custom_api/snowbound-demo_1'
        c=GithubConnector(root, get=lambda url: collected.append(url) or [])
        self.assertEqual(c.read('owner/demo'), [])
        self.assertEqual(len(collected), 1)
        self.assertTrue(collected[0].startswith(root+'/repos/owner/demo/issues?'))
    def test_rejects_unsafe_custom_gateway(self):
        for url in (
            'https://sprite.internal/v1/gateway/custom_api/x',
            'http://sprite.internal.evil/v1/gateway/custom_api/x',
            'http://user@sprite.internal/v1/gateway/custom_api/x',
            'http://sprite.internal:80/v1/gateway/custom_api/x',
            'http://sprite.internal/v1/gateway/custom_api/x/extra',
            'http://sprite.internal/v1/gateway/custom_api/%2e%2e',
            'http://sprite.internal/v1/gateway/custom_api/x?foo=bar',
            'http://sprite.internal/v1/gateway/custom_api/x#foo',
            'http://sprite.internal/v1/gateway/wrong-provider/x',
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                GithubConnector(url)
