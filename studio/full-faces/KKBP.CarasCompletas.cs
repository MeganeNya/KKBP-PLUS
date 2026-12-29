// KKBP Caras completas: makes the faces saved in the ExpressionControl panel (L key) also keep
// KKPE's face blend shape sliders, the eyebrow opening and the gaze target (the one Timeline
// animates, which is what moves the irises). ExpressionControl's own files are not
// modified: the extra values live in BepInEx/plugins/ExpressionControl_Extras.xml, by face guid.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Xml;
using BepInEx;
using BepInEx.Logging;
using HarmonyLib;
using UnityEngine;

[BepInPlugin("kkbp.carascompletas", "KKBP Full Faces", "1.1.2")]
[BepInProcess("CharaStudio")]
public sealed class CarasCompletas : BaseUnityPlugin
{
    struct Key : IEquatable<Key>
    {
        public string Renderer, Blend;
        public Key(string r, string b) { Renderer = r; Blend = b; }
        public bool Equals(Key o) { return Renderer == o.Renderer && Blend == o.Blend; }
        public override bool Equals(object o) { return o is Key && Equals((Key)o); }
        public override int GetHashCode() { return Renderer.GetHashCode() * 31 + Blend.GetHashCode(); }
    }

    sealed class Extras
    {
        public float? Brow;
        public Vector3? Gaze;   // Studio's look-at target, local to the head; null = eyes not using it
        public readonly Dictionary<Key, float> Sliders = new Dictionary<Key, float>();
    }

    // What this plugin put on a character, and what was there before, to undo it on the next face.
    sealed class Applied
    {
        public readonly Dictionary<Key, float> Set = new Dictionary<Key, float>();
        public readonly Dictionary<Key, float?> Before = new Dictionary<Key, float?>();
        public float? BrowSet;
        public float BrowBefore;
        public Vector3? GazeSet;
        public Vector3 GazeBefore;
        public int GazePtnBefore;
    }

    const int GazeTarget = 4;   // eyesLookPtn that follows Studio's target
    const string Guid = "kkbp.carascompletas";
    static ManualLogSource _log;
    static string _path;
    static Dictionary<string, Extras> _faces = new Dictionary<string, Extras>();
    static bool _loadFailed;
    static readonly Dictionary<ChaControl, Applied> _applied = new Dictionary<ChaControl, Applied>();
    static int _saving;
    static Extras _captured;

    static FieldInfo _female, _oci, _expression, _exprGuid, _exprName, _exprMouth;
    static MethodInfo _currentData;
    static Type _poseController;
    static FieldInfo _editor, _renderers, _dirty, _renderer, _weight;
    static MethodInfo _setWeight, _nonDirty;
    Harmony _harmony;

    void Start()
    {
        _log = Logger;
        _path = Path.Combine(Paths.PluginPath, "ExpressionControl_Extras.xml");
        try
        {
            Resolve();
            LoadFile();
            var control = _control;
            var data = _data;
            _harmony = new Harmony(Guid);
            foreach (var name in new[] { "XML_SaveNewExpression", "XML_UpdateExpression" })
                _harmony.Patch(Need(AccessTools.Method(control, name), name),
                    new HarmonyMethod(typeof(CarasCompletas), "BeforeSave"),
                    new HarmonyMethod(typeof(CarasCompletas), "AfterSave"), null,
                    new HarmonyMethod(typeof(CarasCompletas), "EndSave"), null);
            _harmony.Patch(Need(AccessTools.Method(control, "XML_DeleteExpression"), "XML_DeleteExpression"),
                null, new HarmonyMethod(typeof(CarasCompletas), "AfterDelete"));
            _harmony.Patch(Need(AccessTools.Method(data, "ApplyExpression"), "ApplyExpression"),
                null, new HarmonyMethod(typeof(CarasCompletas), "AfterApply"));
            _harmony.Patch(Need(AccessTools.Method(data, "Update"), "Update"),
                null, new HarmonyMethod(typeof(CarasCompletas), "AfterGet"));
        }
        catch (Exception e)
        {
            if (_harmony != null) _harmony.UnpatchSelf();
            Logger.LogError("Turned off, ExpressionControl or KKPE are not the expected ones: " + e.Message);
        }
    }

    static Type _control, _data;

    static void Resolve()
    {
        const string ec = "ExpressionControl.ExpressionControl";
        var control = Need(AccessTools.TypeByName(ec), ec);
        var data = Need(AccessTools.TypeByName(ec + "+FemaleData"), "FemaleData");
        var expr = Need(AccessTools.TypeByName(ec + "+Expression"), "Expression");
        _female = Need(AccessTools.Field(data, "female"), "female");
        _oci = Need(AccessTools.Field(data, "ociFemale"), "ociFemale");
        _expression = Need(AccessTools.Field(data, "expression"), "expression");
        _exprGuid = Need(AccessTools.Field(expr, "guid"), "guid");
        _exprName = Need(AccessTools.Field(expr, "name"), "name");
        _exprMouth = Need(AccessTools.Field(expr, "mouthOpen"), "mouthOpen");
        _currentData = Need(AccessTools.Method(control, "get_currentFemaleData"), "currentFemaleData");

        _poseController = Need(AccessTools.TypeByName("HSPE.PoseController"), "PoseController");
        _editor = Need(AccessTools.Field(_poseController, "_blendShapesEditor"), "_blendShapesEditor");
        _renderers = Need(AccessTools.Field(_editor.FieldType, "_blendRenderers"), "_blendRenderers");
        var br = _renderers.FieldType.GetGenericArguments()[1];
        _dirty = Need(AccessTools.Field(br, "_dirtyBlends"), "_dirtyBlends");
        _renderer = Need(AccessTools.Field(br, "_renderer"), "_renderer");
        _weight = Need(AccessTools.Field(_dirty.FieldType.GetGenericArguments()[1], "weight"), "weight");
        _setWeight = Need(AccessTools.Method(br, "SetBlendShapeWeight", new[] { typeof(string), typeof(float) }), "SetBlendShapeWeight");
        _nonDirty = Need(AccessTools.Method(br, "NonDirty", new[] { typeof(string) }), "NonDirty");
        _control = control;
        _data = data;
    }

    void OnDestroy() { if (_harmony != null) _harmony.UnpatchSelf(); }

    static T Need<T>(T value, string what) where T : class
    {
        if (value == null) throw new MissingMemberException("missing " + what);
        return value;
    }

    // ---------------- ExpressionControl hooks ----------------

    // "Get current expression" reads the mouth's maximum opening, which Studio leaves at 1; the
    // opening seen in Studio is its own mouthOpen.
    static void AfterGet(object __instance)
    {
        var oci = (Studio.OCIChar)_oci.GetValue(__instance);
        if (oci != null) _exprMouth.SetValue(_expression.GetValue(__instance), oci.oiCharInfo.mouthOpen);
    }

    static void BeforeSave(object __instance)
    {
        // Captured first: at the end of the save, the panel applies its own face to the character.
        if (_saving++ > 0) return;
        _captured = null;
        try
        {
            var data = _currentData.Invoke(__instance, null);
            if (data != null) _captured = Capture((ChaControl)_female.GetValue(data), (Studio.OCIChar)_oci.GetValue(data));
        }
        catch (Exception e) { _log.LogError("The sliders could not be read: " + e.Message); }
    }

    static void AfterSave(object __instance, bool __result)
    {
        if (_saving != 1 || !__result || _captured == null) return;
        try
        {
            var expression = _expression.GetValue(_currentData.Invoke(__instance, null));
            var guid = (string)_exprGuid.GetValue(expression);
            if (string.IsNullOrEmpty(guid)) return;
            _faces[guid] = _captured;
            if (SaveFile())
                _log.LogMessage("Face «" + _exprName.GetValue(expression) + "» saved with " + _captured.Sliders.Count +
                                " KKPE sliders, eyebrows" + (_captured.Gaze != null ? " and gaze." : " (the eyes do not follow the gaze target)."));
        }
        catch (Exception e) { _log.LogError("The sliders of the face were not saved: " + e.Message); }
    }

    static void EndSave() { if (_saving > 0) _saving--; }

    static void AfterDelete(object[] __args, bool __result)
    {
        var guid = __args[0] as string;
        if (__result && guid != null && _faces.Remove(guid)) SaveFile();
    }

    static void AfterApply(object __instance)
    {
        if (_saving > 0) return;
        try
        {
            var expression = _expression.GetValue(__instance);
            var guid = expression == null ? null : (string)_exprGuid.GetValue(expression);
            Extras extras = null;
            if (!string.IsNullOrEmpty(guid)) _faces.TryGetValue(guid, out extras);
            Apply((ChaControl)_female.GetValue(__instance), (Studio.OCIChar)_oci.GetValue(__instance), extras);
        }
        catch (Exception e) { _log.LogError("The sliders of the face were not applied: " + e.Message); }
    }

    // ---------------- character ----------------

    // KKPE's renderers that belong to the head mesh (clothes and hair are not part of a face).
    static Dictionary<string, object> FaceRenderers(ChaControl cha)
    {
        var found = new Dictionary<string, object>();
        if (cha == null || cha.objHead == null) return found;
        var pose = cha.GetComponentInChildren(_poseController) ?? cha.GetComponentInParent(_poseController);
        var editor = pose == null ? null : _editor.GetValue(pose);
        var all = editor == null ? null : _renderers.GetValue(editor) as IDictionary;
        if (all == null) return found;
        foreach (var item in all.Values)
        {
            var skin = _renderer.GetValue(item) as SkinnedMeshRenderer;
            if (skin != null && skin.transform.IsChildOf(cha.objHead.transform)) found[skin.name] = item;
        }
        return found;
    }

    static float? Edited(object item, string blend)
    {
        var dirty = (IDictionary)_dirty.GetValue(item);
        return dirty.Contains(blend) ? (float?)(float)_weight.GetValue(dirty[blend]) : null;
    }

    static Extras Capture(ChaControl cha, Studio.OCIChar oci)
    {
        if (cha == null) return null;
        var extras = new Extras { Brow = cha.GetEyebrowOpenMax() };
        foreach (var r in FaceRenderers(cha))
            foreach (DictionaryEntry d in (IDictionary)_dirty.GetValue(r.Value))
                extras.Sliders[new Key(r.Key, (string)d.Key)] = (float)_weight.GetValue(d.Value);
        if (oci != null && oci.lookAtInfo != null && cha.GetLookEyesPtn() == GazeTarget)
            extras.Gaze = oci.lookAtInfo.guideObject.changeAmount.pos;
        return extras;
    }

    static void Apply(ChaControl cha, Studio.OCIChar oci, Extras extras)
    {
        if (cha == null) return;
        Applied was;
        _applied.TryGetValue(cha, out was);
        if (was == null && extras == null) return;
        var renderers = FaceRenderers(cha);

        // Undo the previous face, except what the user or Timeline has changed since.
        if (was != null)
        {
            foreach (var s in was.Set)
            {
                object item;
                if (!renderers.TryGetValue(s.Key.Renderer, out item)) continue;
                var now = Edited(item, s.Key.Blend);
                if (now == null || Mathf.Abs(now.Value - s.Value) > 0.01f) continue;
                var before = was.Before[s.Key];
                if (before != null) _setWeight.Invoke(item, new object[] { s.Key.Blend, before.Value });
                else _nonDirty.Invoke(item, new object[] { s.Key.Blend });
            }
            if (was.BrowSet != null && Mathf.Abs(cha.GetEyebrowOpenMax() - was.BrowSet.Value) < 0.001f)
                cha.ChangeEyebrowOpenMax(was.BrowBefore);
            if (was.GazeSet != null && cha.GetLookEyesPtn() == GazeTarget &&
                (oci.lookAtInfo.guideObject.changeAmount.pos - was.GazeSet.Value).sqrMagnitude < 1e-6f)
            {
                oci.lookAtInfo.guideObject.changeAmount.pos = was.GazeBefore;
                if (was.GazePtnBefore != GazeTarget) oci.ChangeLookEyesPtn(was.GazePtnBefore, false);
            }
            _applied.Remove(cha);
        }
        if (extras == null) return;

        var state = new Applied();
        foreach (var s in extras.Sliders)
        {
            object item;
            if (!renderers.TryGetValue(s.Key.Renderer, out item)) continue;
            state.Before[s.Key] = Edited(item, s.Key.Blend);
            if (_setWeight.Invoke(item, new object[] { s.Key.Blend, s.Value }) != null) state.Set[s.Key] = s.Value;
        }
        if (extras.Brow != null)
        {
            state.BrowBefore = cha.GetEyebrowOpenMax();
            state.BrowSet = extras.Brow;
            cha.ChangeEyebrowOpenMax(extras.Brow.Value);
        }
        if (extras.Gaze != null && oci != null && oci.lookAtInfo != null)
        {
            state.GazePtnBefore = cha.GetLookEyesPtn();
            state.GazeBefore = oci.lookAtInfo.guideObject.changeAmount.pos;
            state.GazeSet = extras.Gaze;
            if (state.GazePtnBefore != GazeTarget) oci.ChangeLookEyesPtn(GazeTarget, false);
            oci.lookAtInfo.guideObject.changeAmount.pos = extras.Gaze.Value;
        }
        foreach (var dead in new List<ChaControl>(_applied.Keys)) if (dead == null) _applied.Remove(dead);
        _applied[cha] = state;
    }

    // ---------------- file ----------------

    static void LoadFile()
    {
        _faces = new Dictionary<string, Extras>();
        if (!File.Exists(_path)) return;
        try
        {
            var doc = new XmlDocument();
            doc.Load(_path);
            foreach (XmlElement face in doc.SelectNodes("/extras/face"))
            {
                var x = new Extras();
                if (face.HasAttribute("browOpen")) x.Brow = XmlConvert.ToSingle(face.GetAttribute("browOpen"));
                if (face.HasAttribute("gazeX"))
                    x.Gaze = new Vector3(XmlConvert.ToSingle(face.GetAttribute("gazeX")),
                        XmlConvert.ToSingle(face.GetAttribute("gazeY")), XmlConvert.ToSingle(face.GetAttribute("gazeZ")));
                foreach (XmlElement s in face.SelectNodes("slider"))
                    x.Sliders[new Key(s.GetAttribute("renderer"), s.GetAttribute("blend"))] = XmlConvert.ToSingle(s.GetAttribute("weight"));
                _faces[face.GetAttribute("guid")] = x;
            }
        }
        catch (Exception e)
        {
            _loadFailed = true;   // never overwrite a file that could not be read
            _log.LogError("Could not read " + _path + ": " + e.Message);
        }
    }

    static bool SaveFile()
    {
        if (_loadFailed) { _log.LogMessage("Sliders not saved: ExpressionControl_Extras.xml is damaged."); return false; }
        var doc = new XmlDocument();
        var root = (XmlElement)doc.AppendChild(doc.CreateElement("extras"));
        foreach (var f in _faces)
        {
            var face = (XmlElement)root.AppendChild(doc.CreateElement("face"));
            face.SetAttribute("guid", f.Key);
            if (f.Value.Brow != null) face.SetAttribute("browOpen", XmlConvert.ToString(f.Value.Brow.Value));
            if (f.Value.Gaze != null)
            {
                face.SetAttribute("gazeX", XmlConvert.ToString(f.Value.Gaze.Value.x));
                face.SetAttribute("gazeY", XmlConvert.ToString(f.Value.Gaze.Value.y));
                face.SetAttribute("gazeZ", XmlConvert.ToString(f.Value.Gaze.Value.z));
            }
            foreach (var s in f.Value.Sliders)
            {
                var slider = (XmlElement)face.AppendChild(doc.CreateElement("slider"));
                slider.SetAttribute("renderer", s.Key.Renderer);
                slider.SetAttribute("blend", s.Key.Blend);
                slider.SetAttribute("weight", XmlConvert.ToString(s.Value));
            }
        }
        var tmp = _path + ".tmp";
        doc.Save(tmp);
        if (File.Exists(_path)) File.Delete(_path);
        File.Move(tmp, _path);
        return true;
    }
}
