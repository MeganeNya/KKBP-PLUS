// KKBP Partial Replace: "Change Character" by parts in CharaStudio, like HS2WearCustom does in
// Honey Select 2. Under the Add > Female/Male list it shows Hair / Face / Body / Clothes / Accessories
// checkboxes and a «Replace» button that swaps only the ticked parts of the selected characters
// with the card picked in the list.
//
// How: the character's current state is saved to memory (so every plugin writes its data), the
// picked card is loaded, and a mixed card is built: vanilla blocks part by part, accessories slot by
// slot (hair accessories travel with the hair) and the plugin data that mixes parts (ABMX bones,
// skin overlays, Material Editor) entry by entry. The mixed card goes to Studio's own ChangeChara,
// so the game and every plugin load it the normal way.
//
// Outfits: a card has seven, and an edited card is often edited only in the one it shows (hair pieces,
// colours, make-up). So the parts always come from the outfit the card shows, whatever outfit the
// character is wearing: see SourceOutfit.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using BepInEx;
using BepInEx.Configuration;
using ExtensibleSaveFormat;
using MessagePack;
using Studio;
using UnityEngine;

[BepInPlugin("kkbp.reemplazoparcial", "KKBP Partial Replace", "1.2.0")]
[BepInProcess("CharaStudio")]
[BepInDependency("com.bepis.bepinex.extendedsave")]
public sealed class ReemplazoParcial : BaseUnityPlugin
{
    ConfigEntry<bool> _hair, _face, _body, _clothes, _acc, _hairAttached, _skinFromFace;
    CharaList[] _lists;
    float _nextListScan;
    CharaList _pendingList;
    string _status;
    float _statusUntil;
    Color _statusColor = Color.white;

    static readonly FieldInfo SortField = typeof(CharaList).GetField("charaFileSort", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
    static readonly FieldInfo SexField = typeof(CharaList).GetField("sex", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
    static readonly FieldInfo ChangeButtonField = typeof(CharaList).GetField("buttonChange", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);

    void Awake()
    {
        _hair = Config.Bind("Parts", "Hair", true, "Replaces the hair together with its hair accessories.");
        _face = Config.Bind("Parts", "Face", true, "Replaces the face (shape, eyes, eyebrows, make-up, overlays and ABMX bones of the head).");
        _body = Config.Bind("Parts", "Body", true, "Replaces the body (shape, skin, nails, overlays, ABMX bones and uncensor).");
        _clothes = Config.Bind("Parts", "Clothes", false, "Replaces the clothes of every outfit.");
        _acc = Config.Bind("Parts", "Accessories", false, "Replaces the accessories that are not hair, in every outfit.");
        _hairAttached = Config.Bind("Options", "Accessories attached to the hair", true,
            "Also counts as a hair accessory what hangs from a hair bone (hair ties, bows on a ponytail).");
        _skinFromFace = Config.Bind("Options", "Body skin like the face", true,
            "If the face and the body come from different cards, the body uses the skin of the face: colour, gloss and the shader " +
            "and the Material Editor settings of the face's material (the body's textures stay).");
    }

    // ---------------------------------------------------------------- UI

    CharaList ActiveList()
    {
        if (!Studio.Studio.IsInstance()) return null;
        if (_lists == null || _lists.Length == 0 || _lists.Any(l => l == null) || Time.realtimeSinceStartup > _nextListScan)
        {
            _lists = Resources.FindObjectsOfTypeAll<CharaList>();
            _nextListScan = Time.realtimeSinceStartup + 5f;
        }
        foreach (var l in _lists)
            if (l != null && l.gameObject.activeInHierarchy) return l;
        return null;
    }

    void OnGUI()
    {
        var list = ActiveList();
        if (list == null) return;
        var button = ChangeButtonField.GetValue(list) as Component;
        if (button == null) return;

        var corners = new Vector3[4];
        ((RectTransform)button.transform).GetWorldCorners(corners);
        float width = Mathf.Max(170f, corners[2].x - corners[0].x);
        var area = new Rect(corners[0].x, Screen.height - corners[0].y + 6f, width, 202f);

        GUI.Box(area, GUIContent.none);
        GUI.Box(area, GUIContent.none);
        GUILayout.BeginArea(new Rect(area.x + 8, area.y + 4, area.width - 16, area.height - 8));
        GUILayout.Label("<b>Partial change</b>");
        _hair.Value = GUILayout.Toggle(_hair.Value, " Hair (with hair accessories)");
        _face.Value = GUILayout.Toggle(_face.Value, " Face");
        _body.Value = GUILayout.Toggle(_body.Value, " Body");
        _clothes.Value = GUILayout.Toggle(_clothes.Value, " Clothes");
        _acc.Value = GUILayout.Toggle(_acc.Value, " Accessories");
        GUI.enabled = _face.Value != _body.Value;
        _skinFromFace.Value = GUILayout.Toggle(_skinFromFace.Value, " Body skin = the face's");
        GUI.enabled = true;
        GUI.enabled = _pendingList == null;
        if (GUILayout.Button("Replace")) _pendingList = list;
        GUI.enabled = true;
        GUILayout.EndArea();

        if (_status != null && Time.realtimeSinceStartup < _statusUntil)
        {
            var style = new GUIStyle(GUI.skin.box) { wordWrap = true, alignment = TextAnchor.MiddleLeft, fontSize = 13 };
            style.normal.textColor = _statusColor;
            var content = new GUIContent(_status);
            float h = style.CalcHeight(content, width + 120f);
            GUI.Box(new Rect(area.x, area.yMax + 4f, width + 120f, h), content, style);
        }
    }

    void Update()
    {
        if (_pendingList == null) return;
        var list = _pendingList;
        _pendingList = null;
        try { Run(list); }
        catch (Exception e)
        {
            Logger.LogError("Partial replace failed: " + e);
            Show("Failed: " + e.Message, Color.red);
        }
    }

    void Show(string text, Color color)
    {
        _status = text;
        _statusColor = color;
        _statusUntil = Time.realtimeSinceStartup + 8f;
        Logger.LogInfo(text);
    }

    // ---------------------------------------------------------------- run

    void Run(CharaList list)
    {
        var sort = SortField.GetValue(list) as CharaFileSort;
        string path = sort != null ? sort.selectPath : null;
        if (string.IsNullOrEmpty(path) || !File.Exists(path)) { Show("First choose a card in the list.", Color.yellow); return; }
        int sex = (int)SexField.GetValue(list);

        var studio = Studio.Studio.Instance;
        var targets = new List<OCIChar>();
        foreach (int key in Singleton<GuideObjectManager>.Instance.selectObjectKey)
        {
            ObjectCtrlInfo info;
            if (!studio.dicObjectCtrl.TryGetValue(key, out info)) continue;
            var oci = info as OCIChar;
            if (oci != null && oci.oiCharInfo.sex == sex && !targets.Contains(oci)) targets.Add(oci);
        }
        if (targets.Count == 0)
        {
            Show("In the Workspace, select " + (sex == 1 ? "a girl" : "a boy") + " to change parts of them.", Color.yellow);
            return;
        }

        var parts = new Parts { Hair = _hair.Value, Face = _face.Value, Body = _body.Value, Clothes = _clothes.Value, Acc = _acc.Value, HairAttached = _hairAttached.Value, SkinFromFace = _skinFromFace.Value };
        if (!parts.Any) { Show("Tick at least one part.", Color.yellow); return; }

        var names = new List<string>();
        foreach (var oci in targets)
        {
            if (parts.All) oci.ChangeChara(path);
            else ReplaceParts(oci, path, parts);
            names.Add(oci.charInfo.chaFile.parameter.fullname);
        }
        Show("Done: " + parts.Describe() + " of «" + Path.GetFileNameWithoutExtension(path) + "» → " + string.Join(", ", names.ToArray()), new Color(0.6f, 1f, 0.6f));
    }

    void ReplaceParts(OCIChar oci, string path, Parts parts)
    {
        var chara = oci.charInfo;
        var source = new ChaFileControl();
        if (!source.LoadCharaFile(path, 255, false, true)) throw new Exception("The card could not be read: " + path);

        byte[] snapshot = Snapshot(chara.chaFile);
        var target = Load(snapshot);
        var mixed = Load(snapshot);
        if (mixed.pngData == null) mixed.pngData = source.pngData;

        var merger = new Merger(target, source, mixed, parts, chara, Logger);
        merger.Run();

        string tmp = Path.Combine(Paths.CachePath, "kkbp_reemplazo_parcial_" + oci.objectInfo.dicKey + ".png");
        using (var fs = File.Create(tmp)) mixed.SaveCharaFile(fs, true);
        oci.ChangeChara(tmp);
        StartCoroutine(DeleteLater(tmp));
        Logger.LogInfo(merger.Report.ToString());
    }

    // Saving runs every plugin's OnCardBeingSaved, so the snapshot holds what is on screen now.
    static byte[] Snapshot(ChaFileControl file)
    {
        byte[] png = file.pngData;
        if (png == null) file.pngData = TinyPng();
        try
        {
            using (var ms = new MemoryStream())
            {
                file.SaveCharaFile(new BinaryWriter(ms), true);
                return ms.ToArray();
            }
        }
        finally { file.pngData = png; }
    }

    static ChaFileControl Load(byte[] bytes)
    {
        var file = new ChaFileControl();
        if (!file.LoadCharaFile(new BinaryReader(new MemoryStream(bytes)), false, false))
            throw new Exception("The current character could not be read again.");
        return file;
    }

    static byte[] TinyPng()
    {
        var tex = new Texture2D(1, 1);
        try { return tex.EncodeToPNG(); }
        finally { Destroy(tex); }
    }

    static IEnumerator DeleteLater(string path)
    {
        yield return new WaitForSeconds(3f);
        try { File.Delete(path); } catch { }
    }
}

sealed class Parts
{
    public bool Hair, Face, Body, Clothes, Acc, HairAttached, SkinFromFace;
    public bool Any { get { return Hair || Face || Body || Clothes || Acc; } }
    public bool All { get { return Hair && Face && Body && Clothes && Acc; } }

    public string Describe()
    {
        var l = new List<string>();
        if (Hair) l.Add("hair");
        if (Face) l.Add("face");
        if (Body) l.Add("body");
        if (Clothes) l.Add("clothes");
        if (Acc) l.Add("accessories");
        return string.Join(", ", l.ToArray());
    }
}

// Builds the mixed card. Sides: T = the character as it is now, S = the picked card.
sealed class Merger
{
    const int EmptyAcc = 120;

    readonly ChaFileControl T, S, M;
    readonly Parts P;
    readonly ChaControl _chara;
    readonly BepInEx.Logging.ManualLogSource _log;
    public readonly StringBuilder Report = new StringBuilder();

    // (side, source outfit, source slot) -> (outfit, slot) places in the mixed card, for every accessory that is kept.
    readonly Dictionary<long, List<KeyValuePair<int, int>>> _accMap = new Dictionary<long, List<KeyValuePair<int, int>>>();
    static readonly List<KeyValuePair<int, int>> Nowhere = new List<KeyValuePair<int, int>>();
    HashSet<string> _faceBones;

    static readonly Dictionary<long, bool> HairPrefabCache = new Dictionary<long, bool>();

    public Merger(ChaFileControl t, ChaFileControl s, ChaFileControl m, Parts p, ChaControl chara, BepInEx.Logging.ManualLogSource log)
    {
        T = t; S = s; M = m; P = p; _chara = chara; _log = log;
    }

    ChaFileControl HairSide { get { return P.Hair ? S : T; } }
    ChaFileControl FaceSide { get { return P.Face ? S : T; } }
    ChaFileControl BodySide { get { return P.Body ? S : T; } }
    ChaFileControl ClothesSide { get { return P.Clothes ? S : T; } }
    ChaFileControl AccSide { get { return P.Acc ? S : T; } }
    // Face and body from different cards: the body skin follows the face.
    bool SkinFromFace { get { return P.SkinFromFace && FaceSide != BodySide; } }

    int SideId(ChaFileControl f) { return f == S ? 1 : 0; }
    static long AccKey(int side, int coord, int slot) { return ((long)side << 40) | ((long)coord << 20) | (uint)slot; }

    // ------------------------------------------------------------ outfits

    int Shown(ChaFileControl f) { return Mathf.Clamp(f.status.coordinateType, 0, Math.Min(M.coordinate.Length, f.coordinate.Length) - 1); }

    // Which outfit of «side» fills outfit c of the mixed card.
    // - The character keeps their clothes: what comes from the card is what the card shows, in every outfit.
    // - The clothes come from the card: its outfits keep their places and the character changes to the one the
    //   card shows; whatever the character was wearing (accessories, hair) moves to that outfit.
    int SourceOutfit(ChaFileControl side, int c)
    {
        int card = Shown(S), worn = Shown(T);
        if (ClothesSide != S) return side == S ? card : c;
        if (side == S) return c;
        return c == card ? worn : c == worn ? card : c;
    }

    bool SameOutfits(ChaFileControl side)
    {
        for (int c = 0; c < M.coordinate.Length; c++) if (SourceOutfit(side, c) != c) return false;
        return true;
    }

    public void Run()
    {
        Report.AppendLine("[Partial replace] " + P.Describe() + " ← " + S.parameter.fullname + " → " + T.parameter.fullname);
        Report.AppendLine("  outfit shown by the card: " + Shown(S) + ", worn by the character: " + Shown(T));
        if (ClothesSide == S) M.status.coordinateType = Shown(S);
        MergeVanilla();
        MergeAccessories();
        MergeExtData();
    }

    // ------------------------------------------------------------ vanilla blocks

    static TObj Clone<TObj>(TObj o) { return MessagePackSerializer.Deserialize<TObj>(MessagePackSerializer.Serialize(o)); }

    void MergeVanilla()
    {
        M.custom.hair = Clone(HairSide.custom.hair);
        M.custom.face = Clone(FaceSide.custom.face);
        M.custom.body = Clone(BodySide.custom.body);
        if (SkinFromFace)
        {
            // The game paints face and body with these body fields; take them from the face's card.
            var fb = FaceSide.custom.body;
            M.custom.body.skinMainColor = fb.skinMainColor;
            M.custom.body.skinSubColor = fb.skinSubColor;
            M.custom.body.skinGlossPower = fb.skinGlossPower;
            Report.AppendLine("  body skin: colour and gloss of the face");
        }
        int n = Math.Min(M.coordinate.Length, S.coordinate.Length);
        for (int c = 0; c < n; c++)
        {
            M.coordinate[c].clothes = Clone(ClothesSide.coordinate[c].clothes);
            // Outfit makeup is part of the face.
            var face = FaceSide.coordinate[SourceOutfit(FaceSide, c)];
            M.coordinate[c].enableMakeup = face.enableMakeup;
            M.coordinate[c].makeup = Clone(face.makeup);
        }
    }

    // ------------------------------------------------------------ accessories

    bool IsHairAcc(ChaFileAccessory.PartsInfo p)
    {
        if (p == null || p.type == EmptyAcc) return false;
        if (P.HairAttached && p.parentKey != null && p.parentKey.StartsWith("a_n_hair", StringComparison.OrdinalIgnoreCase)) return true;
        if (p.type == (int)ChaListDefine.CategoryNo.ao_hair) return true;
        long key = ((long)p.type << 32) | (uint)p.id;
        bool hair;
        if (HairPrefabCache.TryGetValue(key, out hair)) return hair;
        hair = false;
        try
        {
            var info = _chara.lstCtrl.GetListInfo((ChaListDefine.CategoryNo)p.type, p.id);
            if (info != null)
            {
                var go = CommonLib.LoadAsset<GameObject>(info.GetInfo(ChaListDefine.KeyType.MainAB),
                    info.GetInfo(ChaListDefine.KeyType.MainData), false, info.GetInfo(ChaListDefine.KeyType.MainManifest));
                hair = go != null && go.GetComponent<ChaCustomHairComponent>() != null;
            }
        }
        catch (Exception e) { _log.LogWarning("The accessory could not be checked: " + p.type + "/" + p.id + ": " + e.Message); }
        HairPrefabCache[key] = hair;
        return hair;
    }

    void MergeAccessories()
    {
        var hairSide = HairSide;
        var baseSide = AccSide;
        int n = Math.Min(M.coordinate.Length, S.coordinate.Length);
        int hairCount = 0;
        var results = new List<ChaFileAccessory.PartsInfo>[n];
        var hairSlots = new HashSet<int>();
        for (int c = 0; c < n; c++)
        {
            int from = SourceOutfit(baseSide, c);
            var parts = baseSide.coordinate[from].accessory.parts;
            var result = results[c] = new List<ChaFileAccessory.PartsInfo>();
            for (int i = 0; i < parts.Length; i++)
            {
                if (baseSide != hairSide && IsHairAcc(parts[i])) { result.Add(new ChaFileAccessory.PartsInfo()); continue; }
                result.Add(Clone(parts[i]));
                if (parts[i].type != EmptyAcc) Place(baseSide, from, i, c, i);
            }
            if (baseSide == hairSide) continue;
            var hair = hairSide.coordinate[SourceOutfit(hairSide, c)].accessory.parts;
            for (int j = 0; j < hair.Length; j++) if (IsHairAcc(hair[j])) hairSlots.Add(j);
        }

        // Each hair accessory goes to one slot, the same in every outfit (ABMX edits accessories by slot): its own
        // one if it is free in all of them, or the first free one.
        var slots = new Dictionary<int, int>();
        foreach (int j in hairSlots.OrderBy(x => x)) if (FreeEverywhere(results, j)) slots[j] = j;
        foreach (int j in hairSlots.OrderBy(x => x))
        {
            if (slots.ContainsKey(j)) continue;
            int slot = 0;
            while (slots.ContainsValue(slot) || !FreeEverywhere(results, slot)) slot++;
            slots[j] = slot;
        }
        for (int c = 0; c < n; c++)
        {
            var result = results[c];
            if (baseSide != hairSide)
            {
                int from = SourceOutfit(hairSide, c);
                var hair = hairSide.coordinate[from].accessory.parts;
                for (int j = 0; j < hair.Length; j++)
                {
                    if (!IsHairAcc(hair[j])) continue;
                    while (result.Count <= slots[j]) result.Add(new ChaFileAccessory.PartsInfo());
                    result[slots[j]] = Clone(hair[j]);
                    Place(hairSide, from, j, c, slots[j]);
                    if (c == Shown(M)) hairCount++;
                }
            }
            while (result.Count < 20) result.Add(new ChaFileAccessory.PartsInfo());
            M.coordinate[c].accessory.parts = result.ToArray();
        }
        Report.AppendLine("  hair accessories put on: " + hairCount + " (moved to another slot: " + slots.Count(kv => kv.Key != kv.Value) + ")");
    }

    static bool FreeEverywhere(List<ChaFileAccessory.PartsInfo>[] outfits, int slot)
    {
        foreach (var o in outfits) if (slot < o.Count && o[slot].type != EmptyAcc) return false;
        return true;
    }

    void Place(ChaFileControl side, int fromOutfit, int fromSlot, int outfit, int slot)
    {
        long key = AccKey(SideId(side), fromOutfit, fromSlot);
        List<KeyValuePair<int, int>> places;
        if (!_accMap.TryGetValue(key, out places)) _accMap[key] = places = new List<KeyValuePair<int, int>>();
        places.Add(new KeyValuePair<int, int>(outfit, slot));
    }

    // ------------------------------------------------------------ plugin data

    static readonly string[] BodyKeys = {
        "com.deathweasel.bepinex.uncensorselector", "com.snw.bepinex.breastphysicscontroller", "KK_PregnancyPlus",
        "Marco.SkinEffects", "Keitaro.UncensorDetails", "BetterPenetrationController", "com.deathweasel.bepinex.colliders" };
    static readonly string[] ClothesKeys = {
        "KCOX", "com.deathweasel.bepinex.clothingunlocker", "nakay.kk.ClothingBlendShape" };
    // Per-slot accessory plugins: they follow the side whose accessories are kept.
    static readonly string[] AccKeys = {
        "Accessory_States", "madevil.kk.ass", "AAAAAAAAAAAA_Data", "org.njaecha.plugins.objimport", "org.njaecha.plugins.dbde",
        "org.njaecha.plugins.anal", "Accessory_Themes", "Accessory_Parents" };

    void MergeExtData()
    {
        foreach (var k in BodyKeys) CopyWhole(k, BodySide);
        foreach (var k in ClothesKeys) CopyWhole(k, ClothesSide);
        foreach (var k in AccKeys) CopyByOutfit(k, AccSide);

        CopySubkeys("com.deathweasel.bepinex.pushup", new Dictionary<string, ChaFileControl> {
            { "Pushup_BodyData", BodySide }, { "Pushup_BraData", ClothesSide }, { "Pushup_TopData", ClothesSide } });
        CopySubkeys("com.rikkibalboa.bepinex.studioPseudoMaker", new Dictionary<string, ChaFileControl> {
            { "OriginalClothingColors", ClothesSide }, { "OriginalAccessoryColors", AccSide }, { "OriginalAccessoryFloats", AccSide },
            { "OriginalBodyShapeValues", BodySide }, { "OriginalFaceShapeValues", FaceSide }, { "OriginalPushupValue", BodySide } });

        Guard("Hair Accessory Customizer", MergeHairAccessoryCustomizer);
        Guard("ABMX", MergeAbmx);
        Guard("Skin overlays", MergeKsox);
        Guard("Material Editor", MergeMaterialEditor);
    }

    void Guard(string what, Action merge)
    {
        try { merge(); }
        catch (Exception e)
        {
            _log.LogWarning("Partial replace: " + what + " could not be mixed (" + e.Message + "); the current character's one is kept.");
            Report.AppendLine("  " + what + ": not mixed (" + e.Message + ")");
        }
    }

    static PluginData Get(ChaFile f, string key) { return ExtendedSave.GetExtendedDataById(f, key); }

    static PluginData Copy(PluginData d)
    {
        if (d == null) return null;
        return new PluginData { version = d.version, data = d.data == null ? new Dictionary<string, object>() : new Dictionary<string, object>(d.data) };
    }

    void CopyWhole(string key, ChaFileControl side)
    {
        if (side == T) return;
        ExtendedSave.SetExtendedDataById(M, key, Copy(Get(side, key)));
    }

    // Like CopyWhole, but the data that is kept per outfit follows the outfits (SourceOutfit).
    void CopyByOutfit(string key, ChaFileControl side)
    {
        if (SameOutfits(side)) { CopyWhole(key, side); return; }
        var d = Copy(Get(side, key));
        if (d != null)
            foreach (var sub in d.data.Keys.ToArray())
            {
                if (!(d.data[sub] is byte[])) continue;
                try
                {
                    var moved = MoveOutfits(side, Unpack(d.data[sub], false));
                    if (moved != null) d.data[sub] = Pack(moved, false);
                }
                catch (Exception e) { _log.LogWarning("Partial replace: " + key + "/" + sub + " kept as it is on the card: " + e.Message); }
            }
        ExtendedSave.SetExtendedDataById(M, key, d);
    }

    // { outfit: data } or [ { "Coordinate": outfit, … } ]; null when it is neither.
    object MoveOutfits(ChaFileControl side, object data)
    {
        int n = M.coordinate.Length;
        var byOutfit = data as IDictionary;
        if (byOutfit != null)
        {
            var found = new Dictionary<int, object>();
            foreach (DictionaryEntry e in byOutfit)
            {
                if (e.Key is string) return null;
                found[ToInt(e.Key)] = e.Value;
            }
            var result = new Dictionary<object, object>();
            foreach (var e in found) if (e.Key < 0 || e.Key >= n) result[e.Key] = e.Value;
            object v;
            for (int c = 0; c < n; c++) if (found.TryGetValue(SourceOutfit(side, c), out v)) result[c] = v;
            return result;
        }
        var list = data as object[];
        if (list == null) return null;
        var moved = new List<object>();
        foreach (var item in list)
        {
            var entry = item as IDictionary;
            if (entry == null || !entry.Contains("Coordinate")) return null;
            int from = ToInt(entry["Coordinate"]);
            for (int c = 0; c < n; c++) if (SourceOutfit(side, c) == from) moved.Add(With(entry, "Coordinate", c));
        }
        return moved.ToArray();
    }

    static Dictionary<object, object> With(IDictionary entry, string field, object value)
    {
        var copy = new Dictionary<object, object>();
        foreach (DictionaryEntry kv in entry) copy[kv.Key] = kv.Value;
        copy[field] = value;
        return copy;
    }

    void CopySubkeys(string key, Dictionary<string, ChaFileControl> rules)
    {
        var dt = Get(T, key);
        var ds = Get(S, key);
        if (dt == null && ds == null) return;
        var result = Copy(dt) ?? new PluginData { version = ds.version, data = new Dictionary<string, object>() };
        foreach (var rule in rules)
        {
            if (rule.Value == T) continue;
            object v;
            if (ds != null && ds.data != null && ds.data.TryGetValue(rule.Key, out v)) result.data[rule.Key] = v;
            else result.data.Remove(rule.Key);
        }
        ExtendedSave.SetExtendedDataById(M, key, result);
    }

    static object Unpack(object bytes, bool lz4)
    {
        var b = bytes as byte[];
        if (b == null) return null;
        return lz4 ? LZ4MessagePackSerializer.Deserialize<object>(b) : MessagePackSerializer.Deserialize<object>(b);
    }

    static byte[] Pack(object o, bool lz4)
    {
        return lz4 ? LZ4MessagePackSerializer.Serialize<object>(o) : MessagePackSerializer.Serialize<object>(o);
    }

    static object GetData(PluginData d, string sub)
    {
        object v;
        return d != null && d.data != null && d.data.TryGetValue(sub, out v) ? v : null;
    }

    static int ToInt(object o) { return Convert.ToInt32(o); }

    // Where an accessory of one side is in the mixed card: (outfit, slot) places, none if it is not kept.
    List<KeyValuePair<int, int>> Places(ChaFileControl side, int outfit, int slot)
    {
        List<KeyValuePair<int, int>> places;
        return _accMap.TryGetValue(AccKey(SideId(side), outfit, slot), out places) ? places : Nowhere;
    }

    // ABMX accessory bones are per slot for every outfit: keep them only if the slot moves the same way everywhere.
    int MapAccAllCoords(ChaFileControl side, int slot)
    {
        int found = -1;
        for (int c = 0; c < M.coordinate.Length; c++)
            foreach (var place in Places(side, c, slot))
            {
                if (found >= 0 && found != place.Value) return -1;
                found = place.Value;
            }
        return found;
    }

    // HairAccessoryCustomizer: { coordinate: { slot: settings } } for hair accessories.
    void MergeHairAccessoryCustomizer()
    {
        const string key = "com.deathweasel.bepinex.hairaccessorycustomizer";
        var dt = Get(T, key);
        var ds = Get(S, key);
        if (dt == null && ds == null) return;
        var result = new PluginData { version = (dt ?? ds).version, data = new Dictionary<string, object>() };
        var subs = new HashSet<string>();
        if (dt != null && dt.data != null) foreach (var k in dt.data.Keys) subs.Add(k);
        if (ds != null && ds.data != null) foreach (var k in ds.data.Keys) subs.Add(k);
        foreach (var sub in subs)
        {
            object vt = GetData(dt, sub), vs = GetData(ds, sub);
            var merged = new Dictionary<object, object>();
            bool understood = true;
            foreach (var side in new[] { T, S })
            {
                var raw = side == T ? vt : vs;
                if (raw == null) continue;
                var byCoord = Unpack(raw, false) as IDictionary;
                if (byCoord == null) { understood = false; break; }
                foreach (DictionaryEntry ce in byCoord)
                {
                    var bySlot = ce.Value as IDictionary;
                    if (bySlot == null) { understood = false; break; }
                    int coord = ToInt(ce.Key);
                    foreach (DictionaryEntry se in bySlot)
                        foreach (var place in Places(side, coord, ToInt(se.Key)))
                        {
                            object existing;
                            if (!merged.TryGetValue(place.Key, out existing)) merged[place.Key] = existing = new Dictionary<object, object>();
                            ((Dictionary<object, object>)existing)[place.Value] = se.Value;
                        }
                }
                if (!understood) break;
            }
            if (!understood)
            {
                var whole = GetData(Get(HairSide, key), sub);
                if (whole != null) result.data[sub] = whole;
                continue;
            }
            result.data[sub] = Pack(merged, false);
        }
        ExtendedSave.SetExtendedDataById(M, key, result);
    }

    // ABMX "boneData": LZ4 list of [boneName, coordinateModifiers, boneLocation] (no location on older cards).
    void MergeAbmx()
    {
        const string key = "KKABMPlugin.ABMData";
        var dt = Get(T, key);
        var ds = Get(S, key);
        if (dt == null && ds == null) return;
        var result = Copy(dt) ?? new PluginData { version = ds.version, data = new Dictionary<string, object>() };
        var bones = new List<object>();
        int fromSource = 0;
        foreach (var side in new[] { T, S })
        {
            var list = Unpack(GetData(side == T ? dt : ds, "boneData"), true) as object[];
            if (list == null) continue;
            foreach (var item in list)
            {
                var bone = item as object[];
                if (bone == null || bone.Length < 2) throw new Exception("unknown ABMX format");
                string name = bone[0] as string ?? "";
                // Older cards have no location field: those are body/face bones.
                int location = bone.Length > 2 && bone[2] != null ? ToInt(bone[2]) : 0;
                if (location >= 10)
                {
                    int slot = MapAccAllCoords(side, location - 10);
                    if (slot < 0) continue;
                    bone[2] = (byte)Math.Min(255, 10 + slot);
                }
                else if (OwnerOfBone(name) != side) continue;
                // One set of values for every outfit, or one per outfit.
                var values = bone[1] as object[];
                if (values != null && values.Length > 1 && !SameOutfits(side))
                    bone[1] = values.Select((v, c) => { int from = SourceOutfit(side, c); return from < values.Length ? values[from] : v; }).ToArray();
                bones.Add(bone);
                if (side == S) fromSource++;
            }
        }
        if (bones.Count == 0) result.data.Remove("boneData");
        else result.data["boneData"] = Pack(bones.ToArray(), true);
        ExtendedSave.SetExtendedDataById(M, key, result);
        Report.AppendLine("  ABMX: " + bones.Count + " bones (" + fromSource + " from the new card)");
    }

    ChaFileControl OwnerOfBone(string name)
    {
        if (name.IndexOf("hair", StringComparison.OrdinalIgnoreCase) >= 0) return HairSide;
        if (_faceBones == null)
        {
            _faceBones = new HashSet<string> { "cf_s_head", "cf_hit_head" };
            var root = _chara.GetComponentsInChildren<Transform>(true).FirstOrDefault(t => t.name == "cf_J_FaceRoot");
            if (root != null) foreach (var t in root.GetComponentsInChildren<Transform>(true)) _faceBones.Add(t.name);
        }
        if (_faceBones.Contains(name) || name.StartsWith("cf_J_Face") || name.StartsWith("cf_J_Eye") || name.StartsWith("cf_J_Mouth")
            || name.StartsWith("cf_J_Nose") || name.StartsWith("cf_J_Chin") || name.StartsWith("cf_J_Cheek") || name.StartsWith("cf_J_Ear")
            || name.StartsWith("cf_J_Mayu") || name.StartsWith("cf_J_megane"))
            return FaceSide;
        return BodySide;
    }

    // KSOX: "Lookup" { coordinate: { texType: textureId } } plus "_TextureID_<id>" image bytes.
    static readonly HashSet<int> BodyTexTypes = new HashSet<int> { 1, 3 }; // BodyOver, BodyUnder; the rest are face/eyes

    void MergeKsox()
    {
        const string key = "KSOX";
        if (FaceSide == BodySide && SameOutfits(FaceSide)) { CopyWhole(key, FaceSide); return; }
        var dt = Get(T, key);
        var ds = Get(S, key);
        if (dt == null && ds == null) return;
        var result = new PluginData { version = (dt ?? ds).version, data = new Dictionary<string, object>() };
        if (dt != null && dt.data != null)
            foreach (var kv in dt.data)
                if (kv.Key != "Lookup" && !kv.Key.StartsWith("_TextureID_")) result.data[kv.Key] = kv.Value;

        var lookup = new Dictionary<object, object>();
        int nextId = 1;
        foreach (var side in new[] { T, S })
        {
            var d = side == T ? dt : ds;
            var byCoord = Unpack(GetData(d, "Lookup"), false) as IDictionary;
            if (byCoord == null) continue;
            var idMap = new Dictionary<int, int>();
            var outfits = new Dictionary<int, IDictionary>();
            foreach (DictionaryEntry ce in byCoord)
            {
                var types = ce.Value as IDictionary;
                if (types == null) throw new Exception("unknown KSOX format");
                outfits[ToInt(ce.Key)] = types;
            }
            for (int coord = 0; coord < M.coordinate.Length; coord++)
            {
                IDictionary byType;
                if (!outfits.TryGetValue(SourceOutfit(side, coord), out byType)) continue;
                object existing;
                Dictionary<object, object> outTypes;
                if (lookup.TryGetValue(coord, out existing)) outTypes = (Dictionary<object, object>)existing;
                else { outTypes = new Dictionary<object, object>(); lookup[coord] = outTypes; }
                foreach (DictionaryEntry te in byType)
                {
                    int texType = ToInt(te.Key);
                    var owner = BodyTexTypes.Contains(texType) ? BodySide : FaceSide;
                    if (owner != side) continue;
                    int oldId = ToInt(te.Value);
                    int newId;
                    if (!idMap.TryGetValue(oldId, out newId))
                    {
                        var bytes = GetData(d, "_TextureID_" + oldId);
                        if (bytes == null) continue;
                        newId = nextId++;
                        idMap[oldId] = newId;
                        result.data["_TextureID_" + newId] = bytes;
                    }
                    outTypes[texType] = newId;
                }
            }
        }
        if (lookup.Count > 0) result.data["Lookup"] = Pack(lookup, false);
        ExtendedSave.SetExtendedDataById(M, key, result);
    }

    // Material Editor: lists of edits tagged ObjectType (1 clothes, 2 accessory, 3 hair, 4 body/face),
    // CoordinateIndex and Slot; textures live in TextureDictionary and are referenced by TexID.
    static readonly string[] FaceMaterialWords = {
        "face", "mayuge", "eyeline", "hitomi", "sirome", "namida", "tooth", "tang", "canine", "noseline",
        "gag", "matuge", "hohoaka", "eye", "head" };

    ChaFileControl OwnerOfCharacterMaterial(string name)
    {
        string n = (name ?? "").ToLowerInvariant();
        foreach (var w in FaceMaterialWords) if (n.Contains(w)) return FaceSide;
        return BodySide;
    }

    // Lists whose body-skin entries are rebuilt from the face skin. Textures are not: face and body UVs differ.
    static readonly HashSet<string> SkinLookLists = new HashSet<string> {
        "MaterialShaderList", "MaterialFloatPropertyList", "MaterialColorPropertyList", "MaterialKeywordPropertyList" };

    static bool IsFaceSkin(string name)
    {
        string n = (name ?? "").ToLowerInvariant();
        return n.StartsWith("cf_m_face") || n.StartsWith("cm_m_face");
    }

    static bool IsBodySkin(string name)
    {
        string n = (name ?? "").ToLowerInvariant();
        return n.StartsWith("cf_m_body") || n.StartsWith("cm_m_body");
    }

    static string EntryMaterial(IDictionary entry)
    {
        return (entry.Contains("MaterialName") ? entry["MaterialName"] : null) as string;
    }

    static int EntryInt(IDictionary entry, string field) { return entry.Contains(field) ? ToInt(entry[field]) : 0; }

    string _bodyMaterial;
    string BodyMaterialName()
    {
        if (_bodyMaterial != null) return _bodyMaterial;
        _bodyMaterial = _chara.sex == 0 ? "cm_m_body" : "cf_m_body";
        foreach (var r in _chara.GetComponentsInChildren<Renderer>(true))
        {
            if (r.name != "o_body_a" || r.sharedMaterial == null) continue;
            string n = r.sharedMaterial.name.Replace(" (Instance)", "").Trim();
            if (IsBodySkin(n)) _bodyMaterial = n;
            break;
        }
        return _bodyMaterial;
    }

    void MergeMaterialEditor()
    {
        const string key = "com.deathweasel.bepinex.materialeditor";
        var dt = Get(T, key);
        var ds = Get(S, key);
        if (dt == null && ds == null) return;
        var result = new PluginData { version = (dt ?? ds).version, data = new Dictionary<string, object>() };

        var listKeys = new HashSet<string>();
        foreach (var d in new[] { dt, ds })
            if (d != null && d.data != null)
                foreach (var kv in d.data) if (kv.Key != "TextureDictionary") listKeys.Add(kv.Key);

        var textures = new Dictionary<object, object>();
        var texMaps = new Dictionary<int, Dictionary<int, int>> { { 0, new Dictionary<int, int>() }, { 1, new Dictionary<int, int>() } };
        var texDicts = new Dictionary<int, IDictionary> {
            { 0, Unpack(GetData(dt, "TextureDictionary"), false) as IDictionary },
            { 1, Unpack(GetData(ds, "TextureDictionary"), false) as IDictionary } };
        int nextTex = 1;
        int fromSource = 0, skinCopies = 0;
        if (SkinFromFace) foreach (var k in SkinLookLists) listKeys.Add(k);

        foreach (var sub in listKeys)
        {
            var merged = new List<object>();
            bool understood = true;
            foreach (var side in new[] { T, S })
            {
                var raw = GetData(side == T ? dt : ds, sub);
                if (raw == null) continue;
                var entries = Unpack(raw, false) as object[];
                if (entries == null) { understood = false; break; }
                foreach (var e in entries)
                {
                    var entry = e as IDictionary;
                    if (entry == null || !entry.Contains("ObjectType")) { understood = false; break; }
                    if (!KeepMaterialEntry(side, entry, sub)) continue;
                    if (entry.Contains("TexID") && entry["TexID"] != null)
                    {
                        int sid = SideId(side);
                        int oldTex = ToInt(entry["TexID"]);
                        int newTex;
                        if (!texMaps[sid].TryGetValue(oldTex, out newTex))
                        {
                            var dict = texDicts[sid];
                            object bytes = null;
                            if (dict != null) foreach (DictionaryEntry te in dict) if (ToInt(te.Key) == oldTex) { bytes = te.Value; break; }
                            if (bytes == null) continue;
                            newTex = nextTex++;
                            texMaps[sid][oldTex] = newTex;
                            textures[newTex] = bytes;
                        }
                        entry["TexID"] = newTex;
                    }
                    if (ToInt(entry["ObjectType"]) == 2)
                        foreach (var place in Places(side, EntryInt(entry, "CoordinateIndex"), EntryInt(entry, "Slot")))
                            merged.Add(With(With(entry, "CoordinateIndex", place.Key), "Slot", place.Value));
                    else merged.Add(entry);
                    if (side == S) fromSource++;
                    if (SkinFromFace && side == FaceSide && SkinLookLists.Contains(sub) && ToInt(entry["ObjectType"]) == 4
                        && IsFaceSkin(EntryMaterial(entry)))
                    {
                        var copy = new Dictionary<object, object>();
                        foreach (DictionaryEntry kv in entry) copy[kv.Key] = kv.Value;
                        copy["MaterialName"] = BodyMaterialName();
                        merged.Add(copy);
                        skinCopies++;
                    }
                }
                if (!understood) break;
            }
            if (!understood)
            {
                var v = GetData(dt, sub);
                if (v != null) result.data[sub] = v;
                continue;
            }
            if (merged.Count > 0) result.data[sub] = Pack(merged.ToArray(), false);
        }
        if (textures.Count > 0) result.data["TextureDictionary"] = Pack(textures, false);
        ExtendedSave.SetExtendedDataById(M, key, result);
        Report.AppendLine("  Material Editor: " + fromSource + " settings from the new card");
        if (SkinFromFace) Report.AppendLine("  Material Editor: " + skinCopies + " skin settings of the face copied to the body");
    }

    bool KeepMaterialEntry(ChaFileControl side, IDictionary entry, string sub)
    {
        int type = ToInt(entry["ObjectType"]);
        switch (type)
        {
            case 1: return side == ClothesSide;
            case 2: return Places(side, EntryInt(entry, "CoordinateIndex"), EntryInt(entry, "Slot")).Count > 0;
            case 3: return side == HairSide;
            case 4:
            {
                // The body skin's look is rebuilt from the face skin in MergeMaterialEditor.
                if (SkinFromFace && SkinLookLists.Contains(sub) && IsBodySkin(EntryMaterial(entry))) return false;
                object name = entry.Contains("MaterialName") ? entry["MaterialName"] : entry.Contains("RendererName") ? entry["RendererName"] : null;
                return OwnerOfCharacterMaterial(name as string) == side;
            }
            default: return side == T;
        }
    }
}
