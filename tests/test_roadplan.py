"""Exercise timing invariants, preflight, and a simulated same-rate Resolve write."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from roadplan import compile_plan
from place_video import apply, check_rows
from resolve_probe import snapshot


def fixture():
    return json.loads((ROOT / "examples" / "route.json").read_text(encoding="utf-8"))


class Timing(unittest.TestCase):
    def test_full_route(self):
        plan = compile_plan(fixture())
        self.assertEqual((plan["frames"], plan["seconds"]), (980, 39.2))
        rows = {r["id"]: r for r in plan["rows"]}
        self.assertEqual(rows["over"]["end"], 877)
        self.assertEqual(rows["over"]["speed_percent"], 300)
        self.assertEqual(rows["pass"]["src"][0], rows["lead"]["src"][1])
        self.assertEqual(rows["pass"]["start"], rows["why"]["end"])
        self.assertFalse(rows["rush"]["source_audio"])
        self.assertTrue(rows["tease"]["source_audio"])
        self.assertEqual(rows["rush"]["vo"], [685,770])

    def test_offset_fractional_project(self):
        raw = fixture()
        raw.update(fps="30000/1001", record_start=108000)
        plan = compile_plan(raw)
        self.assertEqual(plan["end"], 108980)
        self.assertEqual(plan["rows"][-1]["start"], 108825)
        self.assertAlmostEqual(plan["seconds"], 980 * 1001 / 30000, places=3)

    def test_missing_unseen_frames(self):
        for src in ([309,370],[311,370]):
            raw = fixture()
            raw["events"][6]["src"] = src
            with self.assertRaises(ValueError):
                compile_plan(raw)

    def test_no_fast_forward_after_explanation(self):
        raw = fixture()
        raw["events"][6].update(kind="travel",frames=20)
        with self.assertRaises(ValueError):
            compile_plan(raw)

    def test_no_speedup_of_sync(self):
        raw = fixture()
        raw["events"][3]["frames"] = 80
        with self.assertRaises(ValueError):
            compile_plan(raw)

    def test_no_vo_overhang(self):
        raw = fixture()
        raw["events"][8]["vo"] = [3,112]
        with self.assertRaises(ValueError):
            compile_plan(raw)

    def test_invalid_recap(self):
        for fix in ({"on":"enter"},{"at":150},{"frames":156}):
            raw = fixture()
            raw["recaps"][0].update(**fix)
            with self.assertRaises(ValueError):
                compile_plan(raw)

    def test_overlapping_broll(self):
        raw = fixture()
        raw["recaps"].append(dict(raw["recaps"][0],id="extra",at=56))
        with self.assertRaises(ValueError):
            compile_plan(raw)


def mock_app():
    media = Obj(GetUniqueId=lambda: "drive", GetClipProperty={"FPS":"25","Frames":"5000"}.get)
    folder = Obj(GetClipList=lambda:[media])
    clips = []
    def append(rows):
        r = rows[0]
        assert r["mediaType"] == 1 and r["trackIndex"] == 1
        pos, x = r["recordFrame"], r["startFrame"]
        item = Obj(title="new", speed=100.0)
        item.GetName = lambda:item.title
        item.GetUniqueId = lambda:str(pos)
        item.GetMediaPoolItem = lambda:media
        item.GetStart = lambda:pos
        item.GetEnd = lambda:pos+r["endFrame"]-x
        item.GetSpeed = lambda:{"Percentage":item.speed}
        item.GetSourceStartFrame = lambda:x
        def speed(s):
            assert s["RippleTimeline"] is False
            item.speed=s["Percentage"]
            return True
        item.SetSpeed = speed
        item.SetName = lambda text:setattr(item, "title", text) is None
        item.SetProperties = lambda props:props["RetimeProcess"] == 1
        clips.append(item)
        return [item]
    pool=Obj(GetRootFolder=lambda:folder, AppendToTimeline=append)
    tl=Obj(GetUniqueId=lambda:"t",GetName=lambda:"demo",GetStartFrame=lambda:0,
           GetEndFrame=lambda:980,GetTrackCount=lambda kind:int(kind=="video"),
           GetStartTimecode=lambda:"00:00:00:00", GetMarkers=lambda:{},
           GetTrackName=lambda *args:"cover",GetIsTrackEnabled=lambda *args:True,
           GetIsTrackLocked=lambda *args:False,GetItemListInTrack=lambda *args:clips,
           GetSetting={"timelineFrameRate":25, "timelineResolutionWidth":3840,
                       "timelineResolutionHeight":2160}.get,
           Export=lambda name,mode:bool(Path(name).write_text("stub")))
    project=Obj(GetName=lambda:"test",GetUniqueId=lambda:"p",
                GetCurrentTimeline=lambda:tl,GetMediaPool=lambda:pool)
    resolve=Obj(GetProjectManager=lambda:Obj(GetCurrentProject=lambda:project),
                EXPORT_DRT="drt", RETIME_NEAREST=1)
    return resolve, tl, clips


class Placing(unittest.TestCase):
    def setUp(self):
        self.app,self.timeline,self.clips = mock_app()
        self.before=snapshot(self.app)
        self.plan=compile_plan(fixture())
        self.rows=check_rows(self.plan,self.before,1,["over"])
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.backup=Path(folder.name)/"copy.drt"

    def test_refuses_irrelevant_or_doubled_rows(self):
        for ids in (["tease"],["live"],["end"],["over","over"],["absent"]):
            with self.assertRaises(ValueError):
                check_rows(self.plan,self.before,1,ids)

    def test_track_guard(self):
        for prop in (dict(locked=True),dict(enabled=False),dict(items=[dict(start=820,end=865)])):
            state=copy.deepcopy(self.before)
            state["tracks"]["V1"].update(prop)
            with self.assertRaises(ValueError):
                check_rows(self.plan,state,1,["over"])

    def test_write_readback_and_repeat_protection(self):
        result=apply(self.app,self.before,1,self.rows,"drive",self.backup)
        self.assertTrue(self.backup.exists())
        self.assertEqual(len(result),1)
        self.assertEqual(len(self.clips),1)
        self.assertEqual((self.clips[0].GetStart(),self.clips[0].GetEnd(),self.clips[0].speed),
                         (825,877,300))
        with self.assertRaises(ValueError):
            check_rows(self.plan,snapshot(self.app),1,["over"])

    def test_existing_backup_preserved(self):
        self.backup.write_text("keep")
        with self.assertRaises(ValueError):
            apply(self.app,self.before,1,self.rows,"drive",self.backup)
        self.assertEqual(self.backup.read_text(),"keep")
        self.assertFalse(self.clips)

    def test_new_user_edit(self):
        self.timeline.GetMarkers=lambda:{31:{"name":"new marker"}}
        with self.assertRaises(RuntimeError):
            apply(self.app,self.before,1,self.rows,"drive",self.backup)
        self.assertFalse(self.clips)

    def test_changed_working_timeline(self):
        self.timeline.GetUniqueId=lambda:"other"
        with self.assertRaises(RuntimeError):
            apply(self.app,self.before,1,self.rows,"drive",self.backup)
        self.assertFalse(self.clips)
