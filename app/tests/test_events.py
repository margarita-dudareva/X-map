import unittest

from core.events import Signal


class TestSignal(unittest.TestCase):
    def test_connect_and_emit_calls_callback(self):
        received = []
        sig = Signal()
        sig.connect(lambda x, y: received.append((x, y)))
        sig.emit(1, 2)
        self.assertEqual(received, [(1, 2)])

    def test_multiple_subscribers_all_called(self):
        calls = []
        sig = Signal()
        sig.connect(lambda: calls.append("a"))
        sig.connect(lambda: calls.append("b"))
        sig.emit()
        self.assertEqual(calls, ["a", "b"])

    def test_emit_with_no_subscribers_is_noop(self):
        sig = Signal()
        sig.emit(1, 2, key="value")  # не должно бросать исключений

    def test_disconnect_stops_further_calls(self):
        calls = []
        sig = Signal()

        def cb():
            calls.append(1)

        sig.connect(cb)
        sig.emit()
        sig.disconnect(cb)
        sig.emit()
        self.assertEqual(calls, [1])

    def test_disconnect_unknown_callback_is_safe(self):
        sig = Signal()
        sig.disconnect(lambda: None)  # никогда не был подписан

    def test_emit_passes_kwargs(self):
        received = {}
        sig = Signal()
        sig.connect(lambda **kw: received.update(kw))
        sig.emit(obj_id="P-001", floor=2)
        self.assertEqual(received, {"obj_id": "P-001", "floor": 2})


if __name__ == "__main__":
    unittest.main()
