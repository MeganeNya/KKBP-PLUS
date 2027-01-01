using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text;
using BepInEx;
using BepInEx.Bootstrap;
using HarmonyLib;
using Studio;
using UnityEngine;

// A character card dropped on Blender (KKBridge's drop.py): Studio loads it, exports its KKBP model and takes it out again.
//
// They talk through two files in BepInEx/plugins/KKBridge/blender:
//   request.json  {"id", "card", "outfits", "coordinates"}   written by Blender, with a copy of the card beside it
//                 outfits: the slots of the card that go in the model (none: the one Studio puts on). coordinates: as many
//                 as outfits; a clothes file beside the request that is loaded in that slot first, or "" for the card's own.
//   status.json   {"id", "state", "message", "folder"}   written here; state: working, done or error
// The scene that is open is not saved, cleared nor selected: the character is only there while it is exported.
public sealed partial class StudioMotion
{
    [Serializable]
    private class CardRequest
    {
        public string id;
        public string card;
        public int[] outfits;
        public string[] coordinates;
        public string scene, name, clothes;       // a whole scene instead of a card: Scenes.cs
        public string[] parts;
    }

    private const float CardLook = 0.5f;      // seconds between looks for a request
    private const float CardSettle = 3f;      // the plugins finish dressing a new character some frames after it is loaded
    private string cardFolder;
    private float nextCardLook, cardsReady;
    private bool exportingCard;

    private void BindCards()
    {
        cardFolder = Path.Combine(Path.Combine(Paths.PluginPath, "KKBridge"), "blender");
        Application.runInBackground = true;   // Blender is the window in front when the card is dropped
    }

    private void WatchCards()
    {
        WatchScene();
        if (exportingCard || Time.unscaledTime < nextCardLook) return;
        nextCardLook = Time.unscaledTime + CardLook;
        // The scene of CharaStudio is there a minute before its lists: until then no card can be loaded.
        if (!Studio.Studio.IsInstance() || !Singleton<Studio.Info>.IsInstance() || !Singleton<Studio.Info>.Instance.isLoadList) return;
        if (cardsReady == 0f) cardsReady = Time.unscaledTime + 2f;
        if (Time.unscaledTime < cardsReady) return;
        string file = Path.Combine(cardFolder, "request.json");
        if (!File.Exists(file)) return;
        CardRequest request;
        try
        {
            request = JsonUtility.FromJson<CardRequest>(File.ReadAllText(file, Encoding.UTF8));
            File.Delete(file);
        }
        catch (Exception error)                                     // Blender is still writing it: next time
        {
            Logger.LogWarning("Card from Blender: " + error.Message);
            return;
        }
        if (request == null || String.IsNullOrEmpty(request.id) || String.IsNullOrEmpty(request.card) && String.IsNullOrEmpty(request.scene)) return;
        if (writer != null || exportingScene || exportingAll || frameMode || capturingTimeline || IsVmdExporting())
        {
            CardAnswer(request.id, "error", "CharaStudio is busy with another export. Drop the card again when it ends.", null);
            return;
        }
        exportingCard = true;
        if (!String.IsNullOrEmpty(request.scene)) StartCoroutine(ExportSceneFile(request));
        else StartCoroutine(ExportCard(request.id, Path.Combine(cardFolder, Path.GetFileName(request.card)), request.outfits ?? new int[0], request.coordinates ?? new string[0]));
    }

    private void CardAnswer(string id, string state, string message, string folder)
    {
        try
        {
            File.WriteAllText(Path.Combine(cardFolder, "status.json"), "{\"id\": " + JsonString(id) + ", \"state\": " + JsonString(state)
                + ", \"message\": " + JsonString(message) + ", \"folder\": " + JsonString(folder) + "}", new UTF8Encoding(false));
        }
        catch (Exception error) { Logger.LogWarning("Card for Blender: " + error.Message); }
    }

    private IEnumerator ExportCard(string id, string card, int[] outfits, string[] coordinates)
    {
        float started = Time.realtimeSinceStartup;
        OCIChar chara = null;
        string name = null, folder = null, problem = null;
        CardAnswer(id, "working", "Loading the card", null);
        SetStatus("Blender asked for a character: loading its card…");
        yield return null;
        try
        {
            var file = new ChaFileControl();
            if (!file.LoadCharaFile(card, 255, true, true))
                throw new Exception("this game cannot read that card (is it from Koikatsu Sunshine?)");
            name = file.parameter.fullname.Trim();
            if (file.parameter.sex == 0) chara = AddObjectMale.Add(card);
            else chara = AddObjectFemale.Add(card);
            if (chara == null || chara.charInfo == null) throw new Exception("the game did not load the character");
        }
        catch (Exception error)
        {
            problem = "The card could not be loaded: " + error.Message;
            Logger.LogError(error);
        }
        if (problem == null)
        {
            for (float until = Time.realtimeSinceStartup + CardSettle; Time.realtimeSinceStartup < until;) yield return null;
            for (int i = 0; i < outfits.Length && i < coordinates.Length && problem == null; i++)
            {
                if (String.IsNullOrEmpty(coordinates[i])) continue;
                CardAnswer(id, "working", "Putting on clothes " + (i + 1) + " of " + outfits.Length, null);
                try
                {
                    chara.SetCoordinateInfo((ChaFileDefine.CoordinateType)outfits[i], true);
                    chara.LoadClothesFile(Path.Combine(cardFolder, Path.GetFileName(coordinates[i])));
                }
                catch (Exception error) { problem = "Some clothes could not be loaded: " + error.Message; Logger.LogError(error); }
                for (float until = Time.realtimeSinceStartup + CardSettle; Time.realtimeSinceStartup < until;) yield return null;
            }
        }
        if (problem == null)
        {
            CardAnswer(id, "working", "Exporting " + name + (outfits.Length > 1 ? " with " + outfits.Length + " outfits" : ""), null);
            SetStatus("Exporting " + name + " for Blender…");
            var result = new string[2];
            yield return StartCoroutine(ExportCardModel(chara.charInfo, outfits, result));
            folder = result[0];
            problem = result[1];
        }
        if (chara != null)
        {
            try { Studio.Studio.DeleteNode(chara.treeNodeObject); }
            catch (Exception error) { Logger.LogError("The character of the card could not be removed: " + error.Message); }
        }
        string seconds = (Time.realtimeSinceStartup - started).ToString("0") + " s";
        exportingCard = false;
        CardAnswer(id, problem == null ? "done" : "error", problem ?? name + " exported in " + seconds, folder);
        SetStatus(problem ?? name + " is ready for Blender (" + seconds + ").");
    }

    // The KKBP model through KKBP Studio Export, always in T-pose and with those outfits, or the one it wears. result: folder, problem.
    private IEnumerator ExportCardModel(ChaControl character, int[] outfits, string[] result)
    {
        PluginInfo info;
        if (!Chainloader.PluginInfos.TryGetValue("codex.kkbp.studioexport", out info) || info.Instance == null)
        {
            result[1] = "KKBP Studio Export is not installed in CharaStudio.";
            yield break;
        }
        object panel = info.Instance;
        Type type = panel.GetType();
        MethodInfo export = AccessTools.Method(type, "Export", new[] { typeof(ChaControl) });
        FieldInfo busy = AccessTools.Field(type, "busy"), last = AccessTools.Field(type, "lastFolder");
        if (export == null || busy == null || last == null || !(bool)AccessTools.Field(type, "available").GetValue(panel))
        {
            result[1] = "KKBP Studio Export is not available (see the BepInEx log).";
            yield break;
        }
        FieldInfo wanted = AccessTools.Field(type, "outfits");
        if (wanted == null && outfits.Length > 0)
        {
            result[1] = "Choosing the outfits needs KKBP Studio Export 0.1.14 or newer.";
            yield break;
        }
        while ((bool)busy.GetValue(panel)) yield return null;
        // the ticks of its own panel are for what the user exports by hand
        var ticks = new Dictionary<FieldInfo, object>();
        foreach (string tick in new[] { "freezePose", "freezeShapes", "variations", "hitMeshes" })
        {
            FieldInfo field = AccessTools.Field(type, tick);
            if (field == null) continue;
            ticks[field] = field.GetValue(panel);
            field.SetValue(panel, false);
        }
        PatchConstraints();
        pauseConstraints = true;
        if (wanted != null) wanted.SetValue(panel, outfits);
        last.SetValue(panel, null);
        IEnumerator run = null;
        try { run = (IEnumerator)export.Invoke(panel, new object[] { character }); }
        catch (Exception error) { result[1] = "KKBP: " + (error.InnerException ?? error).Message; }
        if (run != null) yield return ((MonoBehaviour)panel).StartCoroutine(run);
        pauseConstraints = false;
        if (wanted != null) wanted.SetValue(panel, null);
        foreach (KeyValuePair<FieldInfo, object> tick in ticks) tick.Key.SetValue(panel, tick.Value);
        string done = last.GetValue(panel) as string;
        if (!String.IsNullOrEmpty(done)) result[0] = Path.GetFileName(done.Replace('\\', '/').TrimEnd('/'));
        if (result[1] == null && (result[0] == null || !File.Exists(Path.Combine(done, "STUDIO_EXPORT.txt"))))
            result[1] = "KKBP could not export this character (EXPORT_ERROR.txt in " + (result[0] ?? "Export_PMX") + ").";
    }
}
