from unittest.mock import patch, MagicMock
from django.test import SimpleTestCase, override_settings
from ai_assist.gemini import _generate_content


@override_settings(GEMINI_API_KEY='test-key', GEMINI_MODEL='test-model')
class RetryTests(SimpleTestCase):
    @patch('ai_assist.gemini.time.sleep')
    @patch('ai_assist.gemini.urlopen')
    def test_recovers_automatically(self, opening, sleep):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"candidates": []}'
        opening.side_effect = [TimeoutError(), response]
        self.assertEqual(_generate_content('hello'), {'candidates': []})
        self.assertEqual(opening.call_count, 2)
        sleep.assert_called_once_with(1)

    @patch('ai_assist.gemini.time.sleep')
    @patch('ai_assist.gemini.urlopen', side_effect=TimeoutError)
    def test_stops_after_three_retries(self, opening, sleep):
        with self.assertRaises(RuntimeError):
            _generate_content('hello')
        self.assertEqual(opening.call_count, 4)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1, 2, 4])
