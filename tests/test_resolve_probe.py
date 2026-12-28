import copy
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import resolve_probe as probe


def mock_resolve():
    media = Obj(GetUniqueId=lambda: "master")
    clip = Obj(GetName=lambda: "测试车", GetUniqueId=lambda: "item-1",
               GetMediaPoolItem=lambda: media, GetStart=lambda: 1025, GetEnd=lambda: 1075,
               GetProperties=lambda: {"AudioVolume": -2.5, "ZoomX": 1.1},
               GetSpeed=lambda: {"Percentage": 125.0}, GetClipEnabled=lambda: False,
               GetSourceStartFrame=lambda: 254, GetSourceEndFrame=lambda: 316,
               GetFades=lambda: {"FadeIn": 5, "FadeOut": 6})
    timeline = Obj(GetName=lambda: "当前剪辑", GetUniqueId=lambda: "tl-1",
                   GetStartFrame=lambda: 1000, GetEndFrame=lambda: 1250,
                   GetStartTimecode=lambda: "00:00:40:00",
                   GetSetting={"timelineFrameRate": 25, "timelineResolutionWidth": "3840",
                               "timelineResolutionHeight": "2160"}.get,
                   GetTrackCount=lambda kind: 1, GetTrackName=lambda kind, i: kind,
                   GetItemListInTrack=lambda kind, i: [] if kind != "audio" else [clip],
                   GetIsTrackEnabled=lambda kind, i: True, GetIsTrackLocked=lambda kind, i: False,
                   GetMarkers=lambda: {10: {"name": "示例", "duration": 1, "customData": "private"}})
    project = Obj(GetName=lambda: "样例", GetUniqueId=lambda: "p-1", GetCurrentTimeline=lambda: timeline)
    manager = Obj(GetCurrentProject=lambda: project)
    return Obj(GetProjectManager=lambda: manager)


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.initial = probe.snapshot(mock_resolve())
        self.edited = copy.deepcopy(self.initial)

    def test_snapshot(self):
        self.assertEqual(set(self.initial["tracks"]), {"ST1", "V1", "A1"})
        item = self.initial["tracks"]["A1"]["items"][0]
        self.assertEqual([item[k] for k in ("start", "end", "media_id", "speed", "volume",
                                           "enabled", "source_start_sec")],
                         [1025, 1075, "master", 125.0, -2.5, False, None])
        self.assertNotIn("private", json.dumps(self.initial))
        self.assertEqual(self.initial["timeline"]["fps"], "25")
        self.assertTrue(probe.compare(self.initial, self.edited)["ok"])

    def test_guard_keeps_audio_and_check_old_and_new_extents(self):
        item = self.edited["tracks"]["A1"]["items"][0]
        item.update(start=1100, end=1150)
        result = probe.compare(self.initial, self.edited, {"V1"}, (1100, 1150))
        self.assertEqual(len(result["issues"]), 2)
        self.assertEqual(result["tracks"]["A1"]["extent"], [1025, 1150])
        self.assertTrue(probe.compare(self.initial, self.edited, {"A1"}, (1025, 1150))["ok"])
        self.assertFalse(probe.compare(self.initial, self.edited, {"A1"}, (1025, 1149))["ok"])

    def test_marker_offsets(self):
        self.edited["markers"]["10"]["name"] = "改名"
        self.assertFalse(probe.compare(self.initial, self.edited, keep_markers=True)["ok"])
        self.assertTrue(probe.compare(self.initial, self.edited, within=(1010, 1011))["ok"])
        self.assertFalse(probe.compare(self.initial, self.edited, within=(10, 11))["ok"])

    def test_track_lock_and_mix(self):
        self.edited["tracks"]["ST1"]["locked"] = True
        self.edited["tracks"]["A1"]["items"][0]["volume"] = -8.0
        self.assertEqual(len(probe.compare(self.initial, self.edited, {"V1"})["issues"]), 2)

    def test_invalid_clip_rejected(self):
        for end in (1025, 1251):
            self.edited["tracks"]["A1"]["items"][0]["end"] = end
            with self.assertRaises(ValueError):
                probe.compare(self.initial, self.edited)

    def test_delta_and_wrong_timeline(self):
        self.edited["timeline"]["end"] += 25
        self.assertFalse(probe.compare(self.initial, self.edited)["ok"])
        self.assertTrue(probe.compare(self.initial, self.edited, delta=25)["ok"])
        self.edited["timeline"]["id"] = "tl-2"
        self.assertFalse(probe.compare(self.initial, self.edited, delta=25)["ok"])

    def test_switch_during_snapshot(self):
        resolve = mock_resolve()
        manager = resolve.GetProjectManager()
        first = manager.GetCurrentProject()
        calls = iter([first, None])
        manager.GetCurrentProject = lambda: next(calls)
        with self.assertRaises(RuntimeError):
            probe.snapshot(resolve)

    def test_cli_checks_offline(self):
        self.edited["tracks"]["ST1"]["enabled"] = False
        for allow, status in (("V1", 1), ("ST1", 0)):
            with patch.object(Path, "read_text", side_effect=map(json.dumps, [self.initial, self.edited])), \
                    patch.object(probe, "connect", side_effect=AssertionError), \
                    redirect_stdout(io.StringIO()) as output:
                self.assertEqual(probe.main(["diff", "a.json", "b.json", "--allow", allow]), status)
                self.assertEqual(json.loads(output.getvalue())["ok"], status == 0)


if __name__ == "__main__":
    unittest.main()
