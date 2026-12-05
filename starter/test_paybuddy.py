import unittest
from unittest.mock import Mock, patch

from paybuddy import send_scenario


class SendScenarioTests(unittest.TestCase):
    def setUp(self):
        self.response = Mock(status_code=200, text='{"received":true}', ok=True)

    @patch("paybuddy.requests.post")
    def test_success_sends_payment_success_event(self, post):
        post.return_value = self.response

        responses = send_scenario(
            scenario="success",
            webhook_url="http://shop.test/webhook",
            order_id=2,
            amount="750.00",
            event_id="evt_success",
        )

        self.assertEqual(responses, [self.response])
        post.assert_called_once_with(
            "http://shop.test/webhook",
            json={
                "event_id": "evt_success",
                "event": "payment.success",
                "order_id": 2,
                "amount": "750.00",
            },
            headers={},
            timeout=5,
        )

    @patch("paybuddy.requests.post")
    def test_repeat_sends_same_event_id_twice(self, post):
        post.return_value = self.response

        responses = send_scenario(
            scenario="repeat",
            webhook_url="http://shop.test/webhook",
            event_id="evt_repeat",
        )

        self.assertEqual(len(responses), 2)
        first_payload = post.call_args_list[0].kwargs["json"]
        second_payload = post.call_args_list[1].kwargs["json"]
        self.assertEqual(first_payload, second_payload)
        self.assertEqual(first_payload["event_id"], "evt_repeat")

    @patch("paybuddy.requests.post")
    def test_wrong_amount_scenario_changes_amount(self, post):
        post.return_value = self.response

        send_scenario(
            scenario="wrong-amount",
            webhook_url="http://shop.test/webhook",
            order_id=1,
            amount="1500.00",
        )

        self.assertEqual(post.call_args.kwargs["json"]["amount"], "1500.01")

    @patch("paybuddy.requests.post")
    def test_unknown_order_scenario_uses_unknown_id(self, post):
        post.return_value = self.response

        send_scenario(
            scenario="unknown-order",
            webhook_url="http://shop.test/webhook",
        )

        self.assertEqual(post.call_args.kwargs["json"]["order_id"], 999999)


if __name__ == "__main__":
    unittest.main()
