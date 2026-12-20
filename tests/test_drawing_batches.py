"""Validate drawing reports without sending input to a real desktop."""
import struct

from test_engine import FakeClient, FakeReader, engine, run


def test_robotic_shape_batches_strokes_without_ocr_or_down_button_reposition():
    client, reader = FakeClient(), FakeReader()
    result = run(engine(client, reader, raw_points=True),
        'DRAG @0.2,0.2 TO @0.4,0.2\nDRAG @0.4,0.2 TO @0.3,0.4\n'
        'DRAG @0.3,0.4 TO @0.2,0.2')
    assert result["ok"] and len(client.executions) == 1 and not reader.calls
    steps, options = client.executions[0]
    assert options["control_epoch"] == client.epoch
    assert options["final_buttons"] == 0
    buttons, points, strokes = 0, [], []
    for step in steps:
        if step.op == "absolute":
            xy = tuple(v / 32767 for v in struct.unpack(">HH", step.report[:4]))
            points.append((xy, buttons))
        else:
            new_buttons = step.report[8]
            if buttons and not new_buttons:
                strokes.append(points)
                points = []
            buttons = new_buttons
    assert len(strokes) == 3 and not buttons and not points
    # Exactly one positioning move with button up and one endpoint with it down;
    # no human-profile curve or overshoot and no connecting line between strokes.
    assert all([held for _, held in stroke] == [0, 1] for stroke in strokes)
    assert all(0.199 <= n <= 0.401 for stroke in strokes for point, _ in stroke for n in point)


def test_unconfirmed_drawing_batch_is_never_replayed_and_requests_release():
    client, reader = FakeClient(), FakeReader()
    client.outcome = False
    result = run(engine(client, reader, raw_points=True),
        'DRAG @0.2,0.2 TO @0.4,0.2\nDRAG @0.4,0.2 TO @0.3,0.4')
    assert not result["ok"] and result["code"] == "input_not_confirmed"
    assert len(client.executions) == 1 and client.releases == 1 and not reader.calls


def test_drawing_raw_points_disabled_sends_nothing():
    client, reader = FakeClient(), FakeReader()
    result = run(engine(client, reader), 'DRAG @0.2,0.2 TO @0.4,0.2')
    assert not result["ok"] and result["code"] == "raw_points_disabled"
    assert not client.executions and not client.frame_calls and not reader.calls
