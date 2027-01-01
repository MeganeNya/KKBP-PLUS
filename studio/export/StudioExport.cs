using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Reflection.Emit;
using System.Text;
using BepInEx;
using BepInEx.Configuration;
using HarmonyLib;
using KKAPI.Maker;
using Studio;
using UnityEngine;
using UnityEngine.UI;
using UObject = UnityEngine.Object;

namespace KKBPStudio
{
    [BepInPlugin("codex.kkbp.studioexport", "KKBP Studio Export", "0.1.15")]
    [BepInDependency("kkbp.kkbpexporter")]
    [BepInProcess("CharaStudio.exe")]
    public class Plugin : BaseUnityPlugin
    {
        public static ChaControl Target;
        static GameObject bodyTop;
        static readonly BindingFlags BF = BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.Static;
        static readonly Type BuilderType = typeof(PmxExpoter).Assembly.GetType("PmxBuilder", true);
        ConfigEntry<KeyboardShortcut> shortcut;
        ConfigEntry<bool> savePreview;
        bool visible = false, busy, available;
        Rect window = new Rect(160, 110, 390, 230);
        string status = "Select a character in Workspace.";
        string lastFolder;
        static List<ExcelData.Param> eyebrowList, mouthList;
        bool freezePose, freezeShapes, variations, hitMeshes;
        string stage;
        // Outfits of the card to put in the model, one "Outfit NN" folder each. Whoever starts the export sets it (KKBridge, with the
        // ticks of its panel); empty: only the one the character wears. The first one is worn while the body is exported.
        int[] outfits;
        const float OutfitSettle = 3f;      // the plugins finish dressing the character some frames after the change
        RectTransform findButton, pmxButton;
        Texture2D toolbarTexture;
        Sprite toolbarSprite;
        float nextToolbarSearch;

        void Awake()
        {
            savePreview = Config.Bind("Export", "Save thumbnail", false, "Save preview.png next to the PMX.");
            shortcut = Config.Bind("Interface", "Show exporter", new KeyboardShortcut(KeyCode.P, KeyCode.LeftControl, KeyCode.LeftShift), "Opens or closes the PMX export panel in Studio.");
            Harmony harmony = null;
            try
            {
                if ((string)typeof(PmxExpoter).GetField("Version").GetRawConstantValue() != "5.06")
                    throw new Exception("This adaptation needs KKBP Exporter 5.06.");
                harmony = new Harmony("codex.kkbp.studioexport");
                int count = 0;
                foreach (Type type in typeof(PmxExpoter).Assembly.GetTypes())
                {
                    if (!(type.Name == "PmxBuilder" || type.DeclaringType == BuilderType || type.Name == "MaterialDataComplete")) continue;
                    IEnumerable<MethodBase> members = type.GetMethods(BF | BindingFlags.DeclaredOnly).Cast<MethodBase>()
                        .Concat(type.GetConstructors(BF | BindingFlags.DeclaredOnly).Cast<MethodBase>());
                    foreach (MethodBase method in members)
                    {
                        if (method.ContainsGenericParameters || method.GetMethodBody() == null) continue;
                        if (!PatchProcessor.GetOriginalInstructions(method).Any(NeedsAdapter)) continue;
                        harmony.Patch(method, transpiler: new HarmonyMethod(typeof(Plugin).GetMethod("Redirect", BF)));
                        count++;
                    }
                }
                harmony.Patch(BuilderType.GetMethod("GetClothesCreateMaterials", BF),
                    transpiler: new HarmonyMethod(typeof(Plugin).GetMethod("RedirectClothesMapping", BF)));
                var bake = BuilderType.GetMethods(BF | BindingFlags.DeclaredOnly)
                    .Where(m => m.Name.Contains("ExportLightTexture") && m.Name.Contains("g__render")).ToArray();
                if (bake.Length != 1) throw new Exception("KKBP's function that bakes _light and _dark was not found.");
                harmony.Patch(bake[0], prefix: new HarmonyMethod(typeof(BakeIsolation).GetMethod("BeforeRender", BF)),
                    postfix: new HarmonyMethod(typeof(BakeIsolation).GetMethod("AfterRender", BF)));
                harmony.Patch(BuilderType.GetMethod("ExportLightTexture", BF), prefix: new HarmonyMethod(typeof(Repeated).GetMethod("BeforeBake", BF)),
                    postfix: new HarmonyMethod(typeof(Repeated).GetMethod("AfterBake", BF)));       // first: the face needs the whole list again
                harmony.Patch(BuilderType.GetMethod("ExportLightTexture", BF), postfix: new HarmonyMethod(typeof(FaceWithoutEyeshadow).GetMethod("AfterBake", BF)));
                harmony.Patch(BuilderType.GetMethod("WriteToTexture2D", BF), prefix: new HarmonyMethod(typeof(Repeated).GetMethod("BeforeTexture", BF)));
                harmony.Patch(typeof(PmxExpoter).Assembly.GetType("PmxLib.TextureWriter", true).GetMethods(BF).Single(m => m.Name == "SaveTex"),
                    prefix: new HarmonyMethod(typeof(Repeated).GetMethod("BeforeSave", BF)));
                harmony.Patch(BuilderType.GetMethod("AddAccessory", BF),
                    transpiler: new HarmonyMethod(typeof(Plugin).GetMethod("RedirectAccessoryMeshes", BF)));
                available = true;
                Logger.LogInfo("Studio export ready; scoped backend adapters: " + count);
            }
            catch (Exception e)
            {
                if (harmony != null) harmony.UnpatchSelf();
                status = "Adaptation not available: " + e.Message;
                Logger.LogError(e);
            }
        }

        void Update()
        {
            if (shortcut.Value.IsDown()) visible = !visible;
            if (findButton == null && Time.unscaledTime >= nextToolbarSearch)
            {
                nextToolbarSearch = Time.unscaledTime + 1f;
                TryCreateToolbarButton();
            }
            if (findButton != null && pmxButton != null)
            {
                pmxButton.anchorMin = findButton.anchorMin;
                pmxButton.anchorMax = findButton.anchorMax;
                pmxButton.pivot = findButton.pivot;
                pmxButton.sizeDelta = findButton.sizeDelta;
                pmxButton.anchoredPosition = findButton.anchoredPosition + new Vector2(40f, 0f);
            }
        }

        void TryCreateToolbarButton()
        {
            // Find belongs to QuickAccessBox and is created after the Studio menu.
            var type = AppDomain.CurrentDomain.GetAssemblies().Select(a => a.GetType("KK_QuickAccessBox.QuickAccessBox")).FirstOrDefault(t => t != null);
            if (type == null) return;
            var instanceField = type.GetField("Instance", BF);
            var interfaceProperty = type.GetProperty("Interface", BF);
            if (instanceField == null || interfaceProperty == null) return;
            object instance = instanceField.GetValue(null);
            if (instance == null) return;
            object ui = interfaceProperty.GetValue(instance, null);
            if (ui == null) return;
            var iconField = ui.GetType().GetField("_toolbarIcon", BF);
            object icon = iconField == null ? null : iconField.GetValue(ui);
            if (icon == null) return;
            var controlProperty = icon.GetType().GetProperty("ControlObject", BF);
            GameObject control = controlProperty == null ? null : controlProperty.GetValue(icon, null) as GameObject;
            if (control == null) return;
            findButton = control.GetComponent<RectTransform>();
            if (findButton == null) return;
            var go = new GameObject("KKBP PMX toolbar button", typeof(RectTransform), typeof(CanvasRenderer), typeof(Image), typeof(Button));
            pmxButton = go.GetComponent<RectTransform>();
            pmxButton.SetParent(findButton.parent, false);
            pmxButton.localScale = Vector3.one;

            toolbarTexture = new Texture2D(32, 32, TextureFormat.RGBA32, false);
            toolbarTexture.name = "KKBP grey toolbar background";
            for (int y = 0; y < 32; y++) for (int x = 0; x < 32; x++)
                toolbarTexture.SetPixel(x, y, x == 0 || x == 31 || y == 0 || y == 31 ? new Color(.7f, .7f, .7f, 1f) : new Color(.43f, .43f, .43f, 1f));
            toolbarTexture.Apply();
            toolbarSprite = Sprite.Create(toolbarTexture, new Rect(0, 0, 32, 32), new Vector2(.5f, .5f));
            var image = go.GetComponent<Image>();
            image.sprite = toolbarSprite;
            var button = go.GetComponent<Button>();
            button.targetGraphic = image;
            button.onClick.AddListener(() => visible = !visible);
            var label = new GameObject("PMX label", typeof(RectTransform), typeof(CanvasRenderer), typeof(Text));
            var labelRect = label.GetComponent<RectTransform>();
            labelRect.SetParent(pmxButton, false);
            labelRect.anchorMin = Vector2.zero; labelRect.anchorMax = Vector2.one;
            labelRect.offsetMin = Vector2.zero; labelRect.offsetMax = Vector2.zero;
            var text = label.GetComponent<Text>();
            text.text = "PMX"; text.font = Resources.GetBuiltinResource<Font>("Arial.ttf");
            text.fontSize = 13; text.fontStyle = FontStyle.Bold;
            text.alignment = TextAnchor.MiddleCenter; text.color = Color.white; text.raycastTarget = false;
        }

        void OnDestroy()
        {
            if (pmxButton != null) UObject.Destroy(pmxButton.gameObject);
            if (toolbarSprite != null) UObject.Destroy(toolbarSprite);
            if (toolbarTexture != null) UObject.Destroy(toolbarTexture);
        }

        void OnGUI()
        {
            if (!Singleton<Studio.Studio>.IsInstance()) return;
            if (visible)
                window = GUILayout.Window(197654321, window, Draw, "KKBP - Export Model for KKBP");
        }

        void Draw(int id)
        {
            var selected = Selected();
            GUILayout.Label(selected == null ? "Select a single character in Workspace." : selected.charInfo.chaFile.parameter.fullname);
            GUILayout.Label("KKBP Exporter 5.06 - current character and clothes");
            bool optionsEnabled = GUI.enabled;
            GUI.enabled = optionsEnabled && !busy;
            GUILayout.BeginHorizontal();
            variations = GUILayout.Toggle(variations, "Export Variations");
            freezePose = GUILayout.Toggle(freezePose, "Freeze Current Pose");
            GUILayout.EndHorizontal();
            GUILayout.BeginHorizontal();
            hitMeshes = GUILayout.Toggle(hitMeshes, "Export Hit Meshes");
            freezeShapes = GUILayout.Toggle(freezeShapes, "Freeze Shape Keys");
            GUILayout.EndHorizontal();
            GUI.enabled = optionsEnabled;
            GUILayout.Label(freezePose ? "The current pose will be exported." : "It will be exported in T-pose.");
            bool prior = GUI.enabled;
            GUI.enabled = prior && available && !busy && selected != null;
            if (GUILayout.Button("Export Model for KKBP", GUILayout.Height(34))) StartCoroutine(Export(selected.charInfo));
            GUI.enabled = prior && !busy;
            if (!String.IsNullOrEmpty(lastFolder) && GUILayout.Button("Open last export"))
            {
                try { System.Diagnostics.Process.Start(lastFolder); } catch (Exception e) { Logger.LogWarning(e); }
            }
            GUI.enabled = prior;
            GUILayout.Label(status);
            if (!busy && GUILayout.Button("Close panel (open with PMX)")) visible = false;
            GUI.DragWindow(new Rect(0, 0, 390, 24));
        }

        static OCIChar Selected()
        {
            var studio = Singleton<Studio.Studio>.Instance;
            if (studio == null || studio.treeNodeCtrl == null) return null;
            var characters = studio.treeNodeCtrl.selectObjectCtrl.OfType<OCIChar>().ToArray();
            return characters.Length == 1 ? characters[0] : null;
        }

        // These adapters are active only during this plugin's export transaction.
        public static ChaControl GetTarget() { return Target != null ? Target : MakerAPI.GetCharacterControl(); }
        public static ChaCustom.CustomBase GetMaker() { return Target != null ? null : MakerAPI.GetMakerBase(); }
        public static GameObject FindTarget(string name)
        {
            if (Target == null) return GameObject.Find(name);
            if (name == "BodyTop") return bodyTop;
            Transform found = Target.GetComponentsInChildren<Transform>(true).FirstOrDefault(t => t.name == name);
            return found == null ? null : found.gameObject;
        }
        public static bool Visible(Renderer renderer) { return Target != null ? renderer.enabled && renderer.gameObject.activeInHierarchy : renderer.isVisible; }
        public static List<ExcelData.Param> Eyebrows(ChaCustom.CustomBase maker) { return Target != null ? eyebrowList : maker.lstEyebrow; }
        public static List<ExcelData.Param> Mouths(ChaCustom.CustomBase maker) { return Target != null ? mouthList : maker.lstMouth; }

        // KKBP 5.06 ignores TryGetValue's result before AddRange for clothing and rendAccessory.
        // A renderer excluded from the PMX has no material names to contribute.
        public static bool TryClothesMaterials(Dictionary<Renderer, List<string>> mapping, Renderer renderer, out List<string> names)
        {
            bool found = mapping.TryGetValue(renderer, out names);
            if (names == null)
            {
                names = new List<string>();
                Debug.LogWarning("[KKBP Studio] No PMX materials for " + renderer.name);
            }
            return found;
        }

        public static IEnumerable<CodeInstruction> RedirectClothesMapping(IEnumerable<CodeInstruction> instructions)
        {
            var lookup = typeof(Dictionary<Renderer, List<string>>).GetMethod("TryGetValue");
            foreach (var instruction in instructions)
            {
                if (instruction.opcode == OpCodes.Callvirt && lookup.Equals(instruction.operand))
                {
                    instruction.opcode = OpCodes.Call;
                    instruction.operand = typeof(Plugin).GetMethod("TryClothesMaterials");
                }
                yield return instruction;
            }
        }

        // KKBP 5.06 expects a MeshRenderer, a mesh and a material on every MeshFilter under the character. A Studio item
        // parented to a bone may have none (the root of "Projector Circle Add"), and the whole export stopped there.
        // KKBP already leaves out the clothes without mesh or material: the same here. The screen effects are left out
        // too: their box around the camera would be a solid block on the character in Blender.
        public static MeshFilter[] AccessoryMeshes(Component root, bool inactive)
        {
            var good = new List<MeshFilter>();
            foreach (MeshFilter filter in root.GetComponentsInChildren<MeshFilter>(inactive))
            {
                var renderer = filter.GetComponent<MeshRenderer>();
                string why = renderer == null ? "no MeshRenderer" : filter.sharedMesh == null ? "no mesh" : null;
                if (why == null)
                {
                    Material[] materials = renderer.sharedMaterials;
                    if (materials.Length < filter.sharedMesh.subMeshCount || materials.Any(m => m == null)) why = "no material";
                    else if (materials.All(m => m.shader != null && m.shader.name.Contains("/Effects/"))) why = "screen effect";
                }
                if (why == null) good.Add(filter);
                else if (renderer == null || renderer.enabled) Debug.LogWarning("[KKBP Studio] Accessory left out (" + why + "): " + filter.name);
            }
            return good.ToArray();
        }

        public static IEnumerable<CodeInstruction> RedirectAccessoryMeshes(IEnumerable<CodeInstruction> instructions)
        {
            int replaced = 0;
            foreach (var instruction in instructions)
            {
                var method = instruction.operand as MethodInfo;
                if (method != null && method.Name == "GetComponentsInChildren" && method.ReturnType == typeof(MeshFilter[]) && method.GetParameters().Length == 1)
                {
                    instruction.opcode = OpCodes.Call;
                    instruction.operand = typeof(Plugin).GetMethod("AccessoryMeshes");
                    replaced++;
                }
                yield return instruction;
            }
            if (replaced != 1) throw new Exception("KKBP's list of accessories was not found.");
        }

        public static bool NeedsAdapter(CodeInstruction instruction)
        {
            var field = instruction.operand as FieldInfo;
            if (instruction.opcode == OpCodes.Ldfld && field != null && field.DeclaringType == typeof(ChaCustom.CustomBase) &&
                (field.Name == "lstEyebrow" || field.Name == "lstMouth")) return true;
            var method = instruction.operand as MethodInfo;
            if (method == null) return false;
            return (method.DeclaringType == typeof(MakerAPI) && method.Name == "GetCharacterControl") ||
                (method.DeclaringType == typeof(GameObject) && method.Name == "Find") ||
                (method.DeclaringType == typeof(Renderer) && method.Name == "get_isVisible") ||
                (method.Name == "get_Instance" && (method.ReturnType == typeof(ChaControl) || method.ReturnType == typeof(ChaCustom.CustomBase)));
        }

        public static IEnumerable<CodeInstruction> Redirect(IEnumerable<CodeInstruction> instructions)
        {
            var code = instructions.ToList();
            for (int i = 0; i < code.Count; i++)
            {
                FieldInfo makerField = code[i].operand as FieldInfo;
                if (code[i].opcode == OpCodes.Ldfld && makerField != null && makerField.DeclaringType == typeof(ChaCustom.CustomBase) &&
                    (makerField.Name == "lstEyebrow" || makerField.Name == "lstMouth"))
                {
                    code[i].opcode = OpCodes.Call;
                    code[i].operand = typeof(Plugin).GetMethod(makerField.Name == "lstEyebrow" ? "Eyebrows" : "Mouths");
                    continue;
                }
                MethodInfo called = code[i].operand as MethodInfo;
                if (called == null) continue;
                if (called.DeclaringType == typeof(MakerAPI) && called.Name == "GetCharacterControl")
                { code[i].opcode = OpCodes.Call; code[i].operand = typeof(Plugin).GetMethod("GetTarget"); }
                else if (called.DeclaringType == typeof(GameObject) && called.Name == "Find" && called.GetParameters().Length == 1)
                { code[i].opcode = OpCodes.Call; code[i].operand = typeof(Plugin).GetMethod("FindTarget"); }
                else if (called.DeclaringType == typeof(Renderer) && called.Name == "get_isVisible")
                { code[i].opcode = OpCodes.Call; code[i].operand = typeof(Plugin).GetMethod("Visible"); }
                else if (called.Name == "get_Instance" && called.ReturnType == typeof(ChaControl))
                { code[i].opcode = OpCodes.Call; code[i].operand = typeof(Plugin).GetMethod("GetTarget"); }
                else if (called.Name == "get_Instance" && called.ReturnType == typeof(ChaCustom.CustomBase))
                {
                    FieldInfo field = i + 1 < code.Count ? code[i + 1].operand as FieldInfo : null;
                    if (field != null && field.Name == "chaCtrl")
                    {
                        code[i].opcode = OpCodes.Nop; code[i].operand = null;
                        code[i + 1].opcode = OpCodes.Call; code[i + 1].operand = typeof(Plugin).GetMethod("GetTarget");
                    }
                    else { code[i].opcode = OpCodes.Call; code[i].operand = typeof(Plugin).GetMethod("GetMaker"); }
                }
            }
            return code;
        }

        static object Call(object instance, string method, params object[] args)
        {
            try
            {
                var info = instance.GetType().GetMethod(method, BF);
                if (info == null) throw new MissingMethodException(instance.GetType().FullName, method);
                return info.Invoke(instance, args);
            }
            catch (TargetInvocationException e) { throw new Exception("KKBP: " + method, e.InnerException ?? e); }
        }
        static void Field(object instance, string name, object value) { instance.GetType().GetField(name, BF).SetValue(instance, value); }
        static void Static(string name, object value) { BuilderType.GetField(name, BF).SetValue(null, value); }

        IEnumerator Export(ChaControl cha)
        {
            if (busy) yield break;
            busy = true;
            status = "Preparing export...";
            yield return null;
            object builder = null;
            string failure = null, report = "";
            bool clean = true;
            int worn = cha.fileStatus.coordinateType, count = cha.chaFile.coordinate.Length;
            int[] list = (outfits ?? new int[0]).Where(o => o >= 0 && o < count).Distinct().ToArray();
            if (list.Length == 0) list = new[] { worn };
            // Each round: the outfit to wear, and KKBP's passes with it (an outfit, or the one after the last for the body).
            // Between rounds the scene is as it was, so the game and its plugins can dress the character.
            var rounds = new List<int[]>();
            int body = list.Length == 1 ? list[0] + 1 : count;
            if (list.Length == 1) rounds.Add(new[] { list[0], list[0], body });
            else
            {
                foreach (int outfit in list) rounds.Add(new[] { outfit, outfit });
                rounds.Add(new[] { list[0], body });
            }
            for (int round = 0; round < rounds.Count && failure == null; round++)
            {
                int[] passes = rounds[round];
                if (cha.fileStatus.coordinateType != passes[0])
                {
                    status = "Changing to outfit " + (passes[0] + 1) + "...";
                    try { cha.ChangeCoordinateTypeAndReload((ChaFileDefine.CoordinateType)passes[0]); }
                    catch (Exception e) { failure = e.ToString(); stage = status; break; }
                    for (float until = Time.realtimeSinceStartup + OutfitSettle; Time.realtimeSinceStartup < until;) yield return null;
                }
                Snapshot snapshot = null;
                BakeIsolation isolation = null;
                try
                {
                    try
                    {
                        if (round == 0)
                        {
                            stage = "Prepare folder";
                            string safe = String.Join("_", cha.chaFile.parameter.fullname.Split(Path.GetInvalidFileNameChars()));
                            lastFolder = Path.Combine(Path.Combine(Paths.GameRootPath, "Export_PMX"), DateTime.Now.ToString("yyyyMMddHHmmssfff") + "_Studio_" + safe);
                            lastFolder = lastFolder.Replace('\\', '/');
                            Directory.CreateDirectory(lastFolder);
                        }
                        stage = "Save scene state";
                        snapshot = new Snapshot(cha);
                        Target = cha;
                        bodyTop = cha.GetComponentsInChildren<Transform>(true).Where(t => t.name == "BodyTop").Select(t => t.gameObject).FirstOrDefault();
                        if (bodyTop == null) throw new Exception("BodyTop of the selected character was not found.");
                        snapshot.Prepare();
                        isolation = new BakeIsolation(cha);
                        BakeIsolation.Current = isolation;
                        stage = "Load the maker's expression lists";
                        eyebrowList = ChaListControl.LoadExcelData("custom/customscenelist.unity3d", "cus_eb_ptn", 0, 0);
                        mouthList = ChaListControl.LoadExcelData("custom/customscenelist.unity3d", "cus_m_ptn", 0, 0);
                        if (eyebrowList == null || mouthList == null) throw new Exception("The original expression lists could not be loaded.");
                        stage = "Prepare T-pose";
                        if (!freezePose) PrepareTpose(cha);
                        if (round == 0)
                        {
                            stage = "Create KKBP exporter";
                            builder = Activator.CreateInstance(BuilderType, true);
                            Field(builder, "exportAll", variations);
                            Field(builder, "exportHitBoxes", hitMeshes);
                            Field(builder, "exportWithEnabledShapekeys", freezeShapes);
                            Field(builder, "exportCurrentPose", freezePose);
                            Field(builder, "baseSavePath", lastFolder + "/");
                            Static("pmxFile", null);
                            stage = "CollectIgnoreList";
                            Call(builder, "CollectIgnoreList");
                            stage = "CreateCharacterInfoData";
                            Call(builder, "CreateCharacterInfoData");
                            stage = "Save KKBP settings";
                            var configType = typeof(PmxExpoter).Assembly.GetType("KKBPExporterConfig", true);
                            var config = Activator.CreateInstance(configType);
                            Field(config, "exportAllOutfits", list.Length > 1);
                            Field(config, "exportAllVariations", variations);
                            Field(config, "exportHitBoxes", hitMeshes);
                            Field(config, "exportCurrentPose", freezePose);
                            Field(config, "exportWithEnabledShapekeys", freezeShapes);
                            Field(config, "exportWithoutPhysics", true);
                            MethodInfo exportConfig = BuilderType.GetMethod("ExportDataToJson", BF).MakeGenericMethod(configType);
                            exportConfig.Invoke(builder, new object[] { config, "KK_KKBPExporterConfig.json" });
                            Static("minCoord", list[0]); Static("maxCoord", body);
                        }
                        else
                        {
                            // KKBP prepares the camera that draws the textures only once, when it has not noted how it was
                            // before; here it was already put back after the previous outfit, so it has to do it again.
                            ((IList)BuilderType.GetField("recoverInfos", BF).GetValue(builder)).Clear();
                            var square = BuilderType.GetField("square", BF).GetValue(builder) as UObject;
                            if (square != null) UObject.Destroy(square);
                        }
                    }
                    catch (Exception e) { failure = e.ToString(); }
                    for (int step = 1; step < passes.Length && failure == null; step++)
                    {
                        int pass = passes[step];
                        Static("nowCoordinate", pass);
                        status = pass == body ? "Exporting body and textures..." : "Exporting clothes and accessories..."
                            + (list.Length > 1 ? " " + (round + 1) + " of " + list.Length : "");
                        stage = status;
                        yield return null;
                        if (round == 0 && pass == list[0] && savePreview.Value)
                        {
                            try { SavePreview(cha, Path.Combine(lastFolder, "preview.png")); }
                            catch (Exception e) { Logger.LogWarning("No preview: " + e.Message); }
                        }
                        IEnumerator run = null;
                        try { run = (IEnumerator)Call(builder, "BuildStart_OG"); }
                        catch (Exception e) { failure = e.ToString(); }
                        while (failure == null && run != null)
                        {
                            bool next = false;
                            object current = null;
                            try { next = run.MoveNext(); if (next) current = run.Current; }
                            catch (Exception e) { failure = e.ToString(); }
                            if (!next || failure != null) break;
                            yield return current;
                        }
                        for (float until = Time.realtimeSinceStartup + 20f; failure == null && !Repeated.Copied();)    // KKBP writes in the background
                        {
                            if (Time.realtimeSinceStartup > until) { failure = "The textures of the repeated pieces could not be copied."; break; }
                            yield return null;
                        }
                        string message = (string)BuilderType.GetField("msg", BF).GetValue(builder);
                        if (!String.IsNullOrEmpty(message.Trim())) { failure = message; break; }
                    }
                    if (failure == null && round == rounds.Count - 1)
                    {
                        try
                        {
                            stage = "ExportAllDataLists";
                            Call(builder, "ExportAllDataLists");
                            if (!File.Exists(Path.Combine(lastFolder, "model.pmx"))
                                || list.Any(o => !File.Exists(Path.Combine(Path.Combine(lastFolder, "Outfit " + o.ToString("00")), "model.pmx"))))
                                throw new Exception("The body and clothes PMX files were not created.");
                        }
                        catch (Exception e) { failure = e.ToString(); }
                    }
                }
                finally
                {
                    if (failure != null || round == rounds.Count - 1)
                    {
                        try { CleanupTemporary(builder); }
                        catch (Exception e) { Logger.LogWarning(e); }
                    }
                    BakeIsolation.Current = null;
                    Repeated.Clear();
                    try { if (isolation != null) isolation.Restore(); }
                    catch (Exception e) { Logger.LogError("Camera restore: " + e.Message); }
                    try { if (snapshot != null) snapshot.Restore(); }
                    catch (Exception e) { failure = (failure ?? "") + "\nRestore: " + e; Logger.LogError(e); }
                    Target = null; bodyTop = null; eyebrowList = null; mouthList = null;
                    if (isolation != null && (round == 0 || !isolation.Clean)) { report = isolation.Report; clean = clean && isolation.Clean; }
                }
            }
            if (cha != null && cha.fileStatus.coordinateType != worn)
            {
                try { cha.ChangeCoordinateTypeAndReload((ChaFileDefine.CoordinateType)worn); }
                catch (Exception e) { Logger.LogError("The outfit could not be put back: " + e.Message); }
            }
            busy = false;
            if (failure != null)
            {
                failure = "Stage: " + stage + "\n" + failure;
                Logger.LogError(failure);
                status = "Failed at " + stage + ". Details: EXPORT_ERROR.txt";
                if (lastFolder != null && Directory.Exists(lastFolder)) File.WriteAllText(Path.Combine(lastFolder, "EXPORT_ERROR.txt"), failure);
            }
            else
            {
                File.WriteAllText(Path.Combine(lastFolder, "STUDIO_EXPORT.txt"), "KKBP Studio Export 0.1.15\nBackend KKBP Exporter 5.06; pose " + (freezePose ? "current" : "T-pose") + ".\nImport model.pmx of the main folder with KKBP in Blender.\n" +
                    "Outfits: " + String.Join(", ", list.Select(o => o.ToString("00")).ToArray()) + "\n" +
                    "Background of the _light and _dark textures: " + report + "\n");
                status = clean ? "Export finished. Scene restored."
                    : "Finished with a WARNING: the textures came out without transparency. Details: STUDIO_EXPORT.txt";
                Logger.LogInfo(lastFolder);
                if (!clean) Logger.LogMessage("KKBP, _light/_dark textures: " + report);
            }
        }

        // One small picture of the character as exported, alone and from the front (it stands at the origin, facing +Z).
        static void SavePreview(ChaControl cha, string path)
        {
            const int size = 512;
            var hidden = new List<Renderer>();
            GameObject eye = null; RenderTexture target = null; Texture2D image = null;
            RenderTexture previous = RenderTexture.active;
            try
            {
                foreach (var renderer in UObject.FindObjectsOfType<Renderer>())
                    if (renderer.enabled && !renderer.transform.IsChildOf(cha.transform)) { renderer.enabled = false; hidden.Add(renderer); }
                Transform head = cha.GetComponentsInChildren<Transform>(true).FirstOrDefault(t => t.name == "cf_j_head");
                float height = (head != null ? head.position.y : 1.4f) + .35f;
                eye = new GameObject("KKBP preview camera");
                var camera = eye.AddComponent<Camera>();
                camera.enabled = false;
                camera.clearFlags = CameraClearFlags.SolidColor;
                camera.backgroundColor = new Color(.5f, .5f, .5f, 1f);
                camera.cullingMask = Camera.main.cullingMask;
                camera.fieldOfView = 20f;
                camera.nearClipPlane = .05f;
                camera.transform.position = new Vector3(0f, height * .5f, height * .55f / Mathf.Tan(10f * Mathf.Deg2Rad));
                camera.transform.rotation = Quaternion.Euler(0f, 180f, 0f);
                target = RenderTexture.GetTemporary(size, size, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.Default, 4);
                camera.targetTexture = target;
                camera.Render();
                RenderTexture.active = target;
                image = new Texture2D(size, size, TextureFormat.RGB24, false);
                image.ReadPixels(new Rect(0, 0, size, size), 0, 0);
                image.Apply();
                File.WriteAllBytes(path, image.EncodeToPNG());
            }
            finally
            {
                RenderTexture.active = previous;
                foreach (var renderer in hidden) renderer.enabled = true;
                if (eye != null) UObject.DestroyImmediate(eye);
                if (target != null) RenderTexture.ReleaseTemporary(target);
                if (image != null) UObject.Destroy(image);
            }
        }

        static void PrepareTpose(ChaControl cha)
        {
            var poses = ChaListControl.LoadExcelData("custom/customscenelist.unity3d", "cus_pose", 1, 0);
            if (poses == null) poses = new List<ExcelData.Param>();
            // Maker also loads the expansion lists; its T-pose may live there.
            for (int i = 14; i < 99; i++)
            {
                var extra = ChaListControl.LoadExcelData("custom/customscenelist_" + i.ToString("00") + ".unity3d", "cus_pose", 1, 0);
                if (extra != null) poses.AddRange(extra);
            }
            var pose = poses.FirstOrDefault(p => p.list.Count > 6 &&
                String.Equals(p.list[4].Trim(), "tpose", StringComparison.OrdinalIgnoreCase) &&
                p.list[cha.chaFile.parameter.sex == 0 ? 5 : 6] != "0");
            if (pose == null) throw new Exception("The maker's original T-pose was not found.");
            cha.LoadAnimation(pose.list[1], pose.list[2], String.Empty);
            cha.animBody.Play("tpose", 0, 0f);
            cha.animBody.Update(0f);
            cha.animBody.speed = 0;
            cha.ChangeEyesBlinkFlag(false);
            cha.ChangeEyesPtn(0, true);
        }

        static void CleanupTemporary(object builder)
        {
            if (builder != null)
            {
                var square = BuilderType.GetField("square", BF).GetValue(builder) as UObject;
                if (square != null) UObject.Destroy(square);
            }
            Type bone = typeof(PmxExpoter).Assembly.GetType("BoneInfo");
            foreach (string name in new[] { "converter", "subconverter" })
            {
                var field = bone.GetField(name, BF);
                var obj = field.GetValue(null) as UObject;
                if (obj != null) UObject.Destroy(obj);
                field.SetValue(null, null);
            }
        }

        // KKBP bakes _light and _dark by drawing each material on a flat mesh at the origin with the MAIN camera
        // and keeping the result's alpha. It only hides scene objects whose pivot is within 3 m of the ground, so
        // the rest of a map was photographed behind the texture, and the camera's own effects (bloom, colour
        // grading, vignette) ran over the bake, changing its colours and filling its alpha. Either way what should
        // be transparent came out opaque: patches over the eyes, brows and clothes in Blender.
        // While baking, nothing but that mesh is drawn and the camera has no effects. Before the first texture an
        // empty shot must come out fully transparent; if not, the export says so instead of failing silently.
        // The eyeshadow is painted into the face's light and dark textures, so it could not be softened in Blender. When the
        // face has one, KKBP bakes the face a second time without it and the two textures go next to the others with
        // another ending, that importers which do not know them ignore. Idea of the official KKBP (2026.12.21, MIT licence).
        static class FaceWithoutEyeshadow
        {
            const string Layer = "_overtex3", Ending = "_no_eyeshadow.png";
            static bool working;
            static void AfterBake(object __instance)
            {
                if (working || Target == null) return;
                FieldInfo rendersField = BuilderType.GetField("meshRenders", BF), pathField = BuilderType.GetField("savePath", BF);
                var renders = (List<Renderer>)rendersField.GetValue(__instance);
                var path = (string)pathField.GetValue(__instance);
                var list = BuilderType.GetField("lightDarkMaterials", BF).GetValue(__instance) as IList;
                var known = list == null ? null : list.Cast<object>().ToArray();
                string apart = path + "/without_eyeshadow";
                Material skin = null; Texture eyeshadow = null;
                working = true;
                try
                {
                    var face = renders.FirstOrDefault(r => r != null && r.name == "cf_O_face");
                    if (face == null) return;
                    skin = face.sharedMaterials.FirstOrDefault(m => m != null && m.HasProperty(Layer) && m.GetTexture(Layer) != null);
                    if (skin == null) return;
                    eyeshadow = skin.GetTexture(Layer);
                    skin.SetTexture(Layer, null);
                    rendersField.SetValue(__instance, new List<Renderer> { face });
                    pathField.SetValue(__instance, apart);
                    Directory.CreateDirectory(apart + "/pre_light"); Directory.CreateDirectory(apart + "/pre_dark");
                    BuilderType.GetMethod("ExportLightTexture", BF).Invoke(__instance, null);
                    foreach (string kind in new[] { "light", "dark" })
                        foreach (string file in Directory.GetFiles(apart + "/pre_" + kind, "*_" + kind + ".png"))
                        {
                            string target = path + "/pre_" + kind + "/" + Path.GetFileNameWithoutExtension(file) + Ending;
                            if (File.Exists(target)) File.Delete(target);
                            File.Move(file, target);
                        }
                }
                catch (Exception e) { Debug.LogWarning("KKBP Studio Export: no face without eyeshadow: " + (e.InnerException ?? e).Message); }
                finally
                {
                    if (eyeshadow != null) skin.SetTexture(Layer, eyeshadow);
                    rendersField.SetValue(__instance, renders);
                    pathField.SetValue(__instance, path);
                    if (known != null) { list.Clear(); foreach (object item in known) list.Add(item); }
                    try { if (Directory.Exists(apart)) Directory.Delete(apart, true); } catch (IOException) { }
                    working = false;
                }
            }
        }

        // Hair made of accessories has the same lock up to twenty times, and KKBP drew and wrote the textures of every one, which
        // was most of the time of an outfit. Now each different piece is made once and its files are copied for the others.
        // Two pieces are the same one only with the same mesh, shader, keywords, colours, numbers and textures. Material Editor
        // knows the names of all the properties; without it, or with any doubt, a piece is made as always.
        static class Repeated
        {
            static readonly Dictionary<int, string> saved = new Dictionary<int, string>();                       // texture: its first file
            static readonly List<KeyValuePair<string, string>> copies = new List<KeyValuePair<string, string>>();
            static readonly Dictionary<Shader, List<KeyValuePair<string, char>>> ofShader = new Dictionary<Shader, List<KeyValuePair<string, char>>>();
            static List<KeyValuePair<string, char>> names;      // name of a property: T texture, C colour, F number
            static List<Renderer> all;
            static List<KeyValuePair<Renderer, Renderer>> same; // a piece, and the one that is made instead
            static Texture original;

            static void BeforeBake(object __instance)
            {
                all = null; same = null;
                if (Target == null) return;
                try
                {
                    FieldInfo field = BuilderType.GetField("meshRenders", BF);
                    var renders = (List<Renderer>)field.GetValue(__instance);
                    // KKBP mixes in one file the materials that have the same name: those are left alone.
                    var uses = new Dictionary<string, int>();
                    foreach (var renderer in renders)
                        foreach (string name in Names(__instance, renderer)) { int n; uses.TryGetValue(name, out n); uses[name] = n + 1; }
                    string path = (string)BuilderType.GetField("savePath", BF).GetValue(__instance);
                    var firsts = new Dictionary<string, Renderer>();
                    var found = new List<KeyValuePair<Renderer, Renderer>>();
                    foreach (var renderer in renders)
                    {
                        var mine = Names(__instance, renderer);
                        if (mine.Count == 0 || mine.Any(n => uses[n] > 1 || File.Exists(path + "/pre_light/" + n + "_light.png"))) continue;
                        string key = Key(renderer);
                        if (key == null) continue;
                        Renderer first;
                        if (firsts.TryGetValue(key, out first)) found.Add(new KeyValuePair<Renderer, Renderer>(renderer, first));
                        else firsts[key] = renderer;
                    }
                    if (found.Count == 0) return;
                    var left = new HashSet<Renderer>(found.Select(pair => pair.Key));
                    all = renders; same = found;
                    field.SetValue(__instance, renders.Where(renderer => !left.Contains(renderer)).ToList());
                }
                catch (Exception e) { Debug.LogWarning("KKBP Studio Export: repeated pieces not looked for: " + e.Message); }
            }

            static void AfterBake(object __instance)
            {
                if (all == null) return;
                BuilderType.GetField("meshRenders", BF).SetValue(__instance, all);
                var made = (List<string>)BuilderType.GetField("lightDarkMaterials", BF).GetValue(__instance);
                string path = (string)BuilderType.GetField("savePath", BF).GetValue(__instance);
                foreach (var pair in same)
                {
                    List<string> mine = Names(__instance, pair.Key), first = Names(__instance, pair.Value);
                    for (int i = 0; i < mine.Count; i++)
                    {
                        if (!made.Contains(first[i])) continue;         // KKBP does not make that one
                        made.Add(mine[i]);
                        foreach (string kind in new[] { "light", "dark" })
                        {
                            string from = path + "/pre_" + kind + "/" + first[i] + "_" + kind + ".png";
                            if (File.Exists(from)) File.Copy(from, path + "/pre_" + kind + "/" + mine[i] + "_" + kind + ".png", true);
                        }
                    }
                }
                Debug.Log("KKBP Studio Export: " + all.Count + " pieces, " + same.Count + " of them repeated");
                all = null; same = null;
            }

            static List<string> Names(object builder, Renderer renderer)
            {
                MethodInfo where = BuilderType.GetMethod("GetGameObjectPath", BF);
                var cache = (Dictionary<string, List<string>>)BuilderType.GetField("smrMaterialsCache", BF).GetValue(builder);
                List<string> found;
                if (renderer == null || !cache.TryGetValue((string)where.Invoke(where.IsStatic ? null : builder, new object[] { renderer.gameObject }), out found)
                    || found.Count != renderer.sharedMaterials.Length) return new List<string>();
                return found;
            }

            static string Key(Renderer renderer)
            {
                var skinned = renderer as SkinnedMeshRenderer;
                var filter = renderer.GetComponent<MeshFilter>();
                Mesh mesh = skinned != null ? skinned.sharedMesh : filter != null ? filter.sharedMesh : null;
                var block = new MaterialPropertyBlock();
                renderer.GetPropertyBlock(block);
                if (mesh == null || !block.isEmpty) return null;
                var key = new StringBuilder();
                key.Append(mesh.GetInstanceID()).Append('|').Append(skinned != null).Append('|').Append(renderer.gameObject.layer).Append('|')
                    .Append(renderer.shadowCastingMode).Append('|').Append(renderer.receiveShadows).Append('|').Append(renderer.lightProbeUsage);
                if (LightmapSettings.lightProbes != null && renderer.probeAnchor != null) key.Append('|').Append(renderer.probeAnchor.GetInstanceID());
                foreach (var material in renderer.sharedMaterials)
                {
                    if (material == null) return null;
                    var properties = Properties(material);
                    if (properties == null) return null;
                    key.Append("\n").Append(material.shader.GetInstanceID()).Append('|').Append(material.renderQueue).Append('|')
                        .Append(String.Join(" ", material.shaderKeywords.OrderBy(k => k, StringComparer.Ordinal).ToArray()));
                    foreach (var property in properties)
                    {
                        key.Append('|');
                        if (property.Value == 'F') key.Append(material.GetFloat(property.Key).ToString("R"));
                        else if (property.Value == 'C')
                        {
                            Vector4 colour = material.GetVector(property.Key);
                            for (int i = 0; i < 4; i++) key.Append(colour[i].ToString("R")).Append(',');
                        }
                        else
                        {
                            Texture texture = material.GetTexture(property.Key);
                            Vector2 offset = material.GetTextureOffset(property.Key), scale = material.GetTextureScale(property.Key);
                            key.Append(texture == null ? 0 : texture.GetInstanceID()).Append(',').Append(offset.x.ToString("R")).Append(',').Append(offset.y.ToString("R"))
                                .Append(',').Append(scale.x.ToString("R")).Append(',').Append(scale.y.ToString("R"));
                        }
                    }
                }
                return key.ToString();
            }

            static List<KeyValuePair<string, char>> Properties(Material material)
            {
                if (names == null)
                {
                    names = new List<KeyValuePair<string, char>>();
                    Type editor = AppDomain.CurrentDomain.GetAssemblies().Where(a => a.GetName().Name.EndsWith("MaterialEditor"))
                        .Select(a => a.GetType("MaterialEditorAPI.MaterialEditorPluginBase")).FirstOrDefault(t => t != null);
                    FieldInfo field = editor == null ? null : editor.GetField("XMLShaderProperties", BF);
                    var shaders = field == null ? null : field.GetValue(null) as IDictionary;
                    var known = new HashSet<string>();
                    if (shaders != null)
                        foreach (IDictionary shader in shaders.Values)
                            foreach (object data in shader.Values)
                            {
                                string name = (string)data.GetType().GetField("Name", BF).GetValue(data), type = data.GetType().GetField("Type", BF).GetValue(data).ToString();
                                if (type != "Keyword" && known.Add(type + name)) names.Add(new KeyValuePair<string, char>("_" + name, type[0]));
                            }
                }
                if (names.Count == 0) return null;
                List<KeyValuePair<string, char>> found;
                if (!ofShader.TryGetValue(material.shader, out found))
                    ofShader[material.shader] = found = names.Where(name => material.HasProperty(name.Key)).ToList();
                return found.Count == 0 ? null : found;
            }

            // The textures of the material itself: the same picture, used by several pieces, is written once.
            static void BeforeTexture(Texture __3) { original = __3; }
            static bool BeforeSave(Texture __0, string __1)
            {
                bool same = __0 == original;
                original = null;                                        // KKBP may save right after it a converted one
                if (Target == null || !(__0 is Texture2D) || !same) return true;
                string first;
                if (!saved.TryGetValue(__0.GetInstanceID(), out first)) { saved[__0.GetInstanceID()] = __1; return true; }
                if (first != __1) copies.Add(new KeyValuePair<string, string>(first, __1));
                return false;
            }

            public static bool Copied()
            {
                for (int i = copies.Count - 1; i >= 0; i--)
                {
                    try { File.Copy(copies[i].Key, copies[i].Value, true); }
                    catch (IOException) { return false; }               // it is still being written
                    copies.RemoveAt(i);
                }
                return true;
            }
            public static void Clear() { saved.Clear(); copies.Clear(); ofShader.Clear(); original = null; }
        }

        sealed class BakeIsolation
        {
            public static BakeIsolation Current;
            static readonly string[] EffectMethods = { "OnRenderImage", "OnPreRender", "OnPostRender" };
            readonly ChaControl cha;
            readonly bool fog;
            readonly Color shadow, gameShadow;
            readonly Texture ramp, gameRamp;
            readonly List<Renderer> scene = new List<Renderer>(), own = new List<Renderer>();
            readonly List<Behaviour> disabled = new List<Behaviour>();
            bool tested;
            public bool Clean = true;
            public string Report = "not checked.";

            public BakeIsolation(ChaControl cha)
            {
                this.cha = cha; fog = RenderSettings.fog;
                // Studio draws characters with the shadow of its scene: grey and 26 % strong in an empty one, any other
                // in the user's. The character maker uses a nearly black one, 74 % strong; with Studio's, _dark came out
                // almost equal to _light. These are the ones of the game's own settings.
                shadow = Shader.GetGlobalColor(ChaShader._ambientshadowG); ramp = Shader.GetGlobalTexture(ChaShader._RampG);
                ChaShader.ChangeAmbientShaodwColor(Manager.Config.EtcData.shadowDepth);
                gameShadow = Shader.GetGlobalColor(ChaShader._ambientshadowG); gameRamp = GameRamp();
                Isolate();
            }

            // What Manager.Character.UpdateGlobalShader does in the game; in Studio it returns without doing anything.
            static Texture GameRamp()
            {
                var info = Singleton<Manager.Character>.Instance.chaListCtrl.GetListInfo(ChaListDefine.CategoryNo.mt_ramp, Manager.Config.EtcData.rampId);
                string bundle = info == null ? "0" : info.GetInfo(ChaListDefine.KeyType.MainTexAB), texture = info == null ? "0" : info.GetInfo(ChaListDefine.KeyType.MainTex);
                return bundle == "0" || texture == "0" ? null : CommonLib.LoadAsset<Texture2D>(bundle, texture, false, String.Empty);
            }

            static bool IsEffect(MonoBehaviour behaviour)
            {
                for (Type type = behaviour.GetType(); type != null && type != typeof(MonoBehaviour); type = type.BaseType)
                    if (EffectMethods.Any(name => type.GetMethod(name, BF | BindingFlags.DeclaredOnly, null, name == "OnRenderImage" ? new[] { typeof(RenderTexture), typeof(RenderTexture) } : Type.EmptyTypes, null) != null)) return true;
                return false;
            }
            static void Shade(Color shadow, Texture ramp)
            {
                Shader.SetGlobalColor(ChaShader._ambientshadowG, shadow);
                if (ramp != null) ChaShader.ChangeRampTexture(ramp);
            }
            void Disable(Behaviour behaviour) { if (behaviour.enabled) { behaviour.enabled = false; disabled.Add(behaviour); } }

            // Repeated before every texture: Studio and its plugins may switch things back on between frames.
            void Isolate()
            {
                RenderSettings.fog = false;
                Shade(gameShadow, gameRamp);
                foreach (var renderer in UObject.FindObjectsOfType<Renderer>())
                    if (renderer.enabled && !renderer.transform.IsChildOf(cha.transform)) { renderer.enabled = false; scene.Add(renderer); }
                foreach (var terrain in UObject.FindObjectsOfType<Terrain>()) Disable(terrain);
                foreach (var projector in UObject.FindObjectsOfType<Projector>()) Disable(projector);
                if (Camera.main == null) return;
                foreach (var behaviour in Camera.main.GetComponents<MonoBehaviour>())
                    if (behaviour != null && behaviour.enabled && IsEffect(behaviour)) Disable(behaviour);
            }

            static bool EmptyShotIsTransparent()
            {
                const int size = 64;
                var camera = Camera.main;
                RenderTexture previous = camera.targetTexture, active = RenderTexture.active;
                Color background = camera.backgroundColor;
                var target = RenderTexture.GetTemporary(size, size, 24, RenderTextureFormat.ARGB32);
                var image = new Texture2D(size, size, TextureFormat.ARGB32, false);
                try
                {
                    camera.targetTexture = target; camera.backgroundColor = Color.clear;
                    camera.Render();
                    RenderTexture.active = target;
                    image.ReadPixels(new Rect(0, 0, size, size), 0, 0);
                    return image.GetPixels32().All(p => p.a == 0 && p.r == 0 && p.g == 0 && p.b == 0);
                }
                finally
                {
                    camera.targetTexture = previous; camera.backgroundColor = background; RenderTexture.active = active;
                    RenderTexture.ReleaseTemporary(target); UObject.DestroyImmediate(image);
                }
            }

            void Test()
            {
                tested = true;
                if (EmptyShotIsTransparent()) { Report = "transparent, correct."; return; }
                // Something unforeseen still draws: go without every script on the camera.
                foreach (var behaviour in Camera.main.GetComponents<MonoBehaviour>()) if (behaviour != null) Disable(behaviour);
                Clean = EmptyShotIsTransparent();
                Report = Clean ? "transparent after turning off every script of the camera."
                    : "WARNING, something of the scene shows in the textures. Export the character from an empty scene.";
            }

            static void BeforeRender()
            {
                var current = Current;
                if (current == null) return;
                current.Isolate();
                foreach (var renderer in current.cha.GetComponentsInChildren<Renderer>())
                    if (renderer.enabled) { renderer.enabled = false; current.own.Add(renderer); }
                if (!current.tested) current.Test();
            }
            static void AfterRender()
            {
                if (Current == null) return;
                foreach (var renderer in Current.own) if (renderer != null) renderer.enabled = true;
                Current.own.Clear();
            }

            public void Restore()
            {
                RenderSettings.fog = fog;
                Shade(shadow, ramp);
                foreach (var renderer in scene) if (renderer != null) renderer.enabled = true;
                foreach (var behaviour in disabled) if (behaviour != null) behaviour.enabled = true;
            }
        }

        sealed class TransformState
        {
            readonly Transform t, parent;
            readonly Vector3 p, scale;
            readonly Quaternion r;
            readonly int sibling;
            public TransformState(Transform t) { this.t = t; parent = t.parent; p = t.localPosition; r = t.localRotation; scale = t.localScale; sibling = t.GetSiblingIndex(); }
            public void Restore() { if (t == null) return; if (t.parent != parent) t.SetParent(parent, false); t.SetSiblingIndex(sibling); t.localPosition = p; t.localRotation = r; t.localScale = scale; }
        }
        sealed class AnimatorState
        {
            readonly Animator animator;
            readonly RuntimeAnimatorController controller;
            readonly float speed;
            readonly bool enabled;
            readonly List<AnimatorStateInfo> layers = new List<AnimatorStateInfo>();
            public AnimatorState(Animator a) { animator = a; controller = a.runtimeAnimatorController; speed = a.speed; enabled = a.enabled; if (a.isInitialized) for (int i = 0; i < a.layerCount; i++) layers.Add(a.GetCurrentAnimatorStateInfo(i)); }
            public void Restore() { if (animator == null) return; animator.runtimeAnimatorController = controller; for (int i = 0; i < layers.Count; i++) animator.Play(layers[i].fullPathHash, i, layers[i].normalizedTime); animator.speed = speed; animator.enabled = enabled; }
        }
        sealed class CameraState
        {
            readonly Camera camera, copy;
            readonly GameObject temp;
            readonly TransformState transform;
            public CameraState(Camera c) { camera = c; transform = new TransformState(c.transform); temp = new GameObject("KKBP Studio camera backup"); temp.hideFlags = HideFlags.HideAndDontSave; copy = temp.AddComponent<Camera>(); copy.enabled = false; copy.CopyFrom(c); copy.enabled = false; }
            public void Restore() { if (camera != null) { bool enabled = camera.enabled; camera.CopyFrom(copy); camera.enabled = enabled; transform.Restore(); } if (temp != null) UObject.Destroy(temp); }
        }
        sealed class Snapshot
        {
            readonly ChaControl cha;
            readonly float timeScale;
            readonly RenderTexture activeRT;
            readonly List<TransformState> transforms;
            readonly List<AnimatorState> animators;
            readonly Dictionary<Behaviour, bool> behaviours;
            readonly Dictionary<GameObject, bool> active;
            readonly Dictionary<Renderer, bool> renderers;
            readonly Dictionary<SkinnedMeshRenderer, float[]> shapes;
            readonly Dictionary<Material, Material> materials;
            readonly Dictionary<FieldInfo, object> status;
            readonly List<CameraState> cameras;
            readonly List<TransformState> lights;
            readonly float[] openRates;
            Light keyLight; Color keyColor; float keyIntensity;
            static readonly FieldInfo OpenRateField = typeof(FBSBase).GetField("openRate", BF);
            static FBSBase[] FaceControllers(ChaControl cha) { return new FBSBase[] { cha.eyesCtrl, cha.eyebrowCtrl, cha.mouthCtrl }; }

            public Snapshot(ChaControl cha)
            {
                this.cha = cha; timeScale = Time.timeScale; activeRT = RenderTexture.active;
                transforms = cha.GetComponentsInChildren<Transform>(true).Where(t => t != null).Select(t => new TransformState(t)).ToList();
                animators = cha.GetComponentsInChildren<Animator>(true).Where(a => a != null).Select(a => new AnimatorState(a)).ToList();
                behaviours = cha.GetComponentsInChildren<Behaviour>(true).Where(b => b != null).Distinct().ToDictionary(b => b, b => b.enabled);
                active = UObject.FindObjectsOfType<GameObject>().Where(g => g != null).Distinct().ToDictionary(g => g, g => g.activeSelf);
                renderers = UObject.FindObjectsOfType<Renderer>().Where(r => r != null).Distinct().ToDictionary(r => r, r => r.enabled);
                shapes = new Dictionary<SkinnedMeshRenderer, float[]>();
                materials = new Dictionary<Material, Material>();
                foreach (var renderer in cha.GetComponentsInChildren<Renderer>(true))
                {
                    var smr = renderer as SkinnedMeshRenderer;
                    if (smr != null && smr.sharedMesh != null) shapes[smr] = Enumerable.Range(0, smr.sharedMesh.blendShapeCount).Select(i => smr.GetBlendShapeWeight(i)).ToArray();
                    foreach (var mat in renderer.sharedMaterials) if (mat != null && !materials.ContainsKey(mat)) materials.Add(mat, new Material(mat));
                }
                status = cha.fileStatus.GetType().GetFields(BF).Where(f => !f.IsStatic && !f.IsInitOnly).ToDictionary(f => f, f => { object value = f.GetValue(cha.fileStatus); return value is Array ? ((Array)value).Clone() : value; });
                cameras = UObject.FindObjectsOfType<Camera>().Select(c => new CameraState(c)).ToList();
                lights = UObject.FindObjectsOfType<Light>().Select(l => new TransformState(l.transform)).ToList();
                openRates = FaceControllers(cha).Select(c => c != null && OpenRateField != null ? (float)OpenRateField.GetValue(c) : float.NaN).ToArray();
            }
            public void Prepare()
            {
                Time.timeScale = 0;
                foreach (var pair in behaviours) if (pair.Key != null) pair.Key.enabled = false;
                cha.transform.SetParent(null, true);
                cha.transform.position = Vector3.zero; cha.transform.rotation = Quaternion.identity;
                cha.transform.localScale = Vector3.one;
                if (Camera.main == null || UObject.FindObjectsOfType<Light>().Length == 0) throw new Exception("The scene needs an active camera and a light to export the textures.");
                IsolateCharacterLight();
            }
            // KKBP_Exporter bakes _light and _dark by turning FindObjectsOfType<Light>()[0] to face the
            // character and then away from it. In a scene with Studio lights that first light can be a point
            // light (turning it changes nothing: _dark comes out equal to _light) or a light the character's
            // layer ignores. Leave only Studio's character light, white at intensity 1, as in an empty scene.
            // Restore() reactivates the others (active) and puts its colour back.
            void IsolateCharacterLight()
            {
                int layer = LayerMask.NameToLayer("Chara");
                if (layer < 0) layer = 10;
                var all = UObject.FindObjectsOfType<Light>();
                keyLight = all.FirstOrDefault(l => l.name == "Directional Chara")
                    ?? all.FirstOrDefault(l => l.type == LightType.Directional && (l.cullingMask & (1 << layer)) != 0);
                if (keyLight == null) return;
                keyColor = keyLight.color; keyIntensity = keyLight.intensity;
                keyLight.color = Color.white; keyLight.intensity = 1f;
                foreach (var light in all)
                {
                    if (light == keyLight || keyLight.transform.IsChildOf(light.transform) || light.transform.IsChildOf(cha.transform)) continue;
                    light.gameObject.SetActive(false);
                }
            }
            public void Restore()
            {
                try
                {
                    RenderTexture.active = activeRT;
                    foreach (var pair in active) if (pair.Key != null) pair.Key.SetActive(pair.Value);
                    foreach (var pair in renderers) if (pair.Key != null) pair.Key.enabled = pair.Value;
                    foreach (var c in cameras) c.Restore();
                    foreach (var l in lights) l.Restore();
                    if (keyLight != null) { keyLight.color = keyColor; keyLight.intensity = keyIntensity; }
                    foreach (var pair in status) pair.Key.SetValue(cha.fileStatus, pair.Value);
                    cha.ChangeEyesPtn(cha.fileStatus.eyesPtn, true);
                    cha.ChangeEyesOpenMax(cha.fileStatus.eyesOpenMax);
                    cha.ChangeEyesBlinkFlag(cha.fileStatus.eyesBlink);
                    cha.ChangeEyesShaking(cha.fileStatus.eyesYure);
                    cha.ChangeMouthPtn(cha.fileStatus.mouthPtn, true);
                    cha.ChangeMouthOpenMax(cha.fileStatus.mouthOpenMax);
                    cha.ChangeEyebrowPtn(cha.fileStatus.eyebrowPtn, true);
                    cha.ChangeEyebrowOpenMax(cha.fileStatus.eyebrowOpenMax);
                    // With blinking off the eye openness depends on the order of the calls above:
                    // ChangeEyesOpenMax forces openRate = eyesOpenMax, ChangeEyesBlinkFlag(false) forces it to 1.
                    // A loaded scene ends with the first, so restoring in this order opened the eyes in Studio
                    // after every export and the next EXPORT ALL captured a different face. Put back the exact
                    // openRate each face controller had before the export.
                    var face = FaceControllers(cha);
                    for (int i = 0; i < face.Length; i++) if (face[i] != null && !float.IsNaN(openRates[i])) face[i].SetOpenRateForce(openRates[i]);
                    foreach (var a in animators) a.Restore();
                    foreach (var t in transforms) t.Restore();
                    foreach (var pair in shapes) if (pair.Key != null) for (int i = 0; i < pair.Value.Length; i++) pair.Key.SetBlendShapeWeight(i, pair.Value[i]);
                    foreach (var pair in materials) { if (pair.Key != null) pair.Key.CopyPropertiesFromMaterial(pair.Value); UObject.Destroy(pair.Value); }
                    foreach (var pair in behaviours) if (pair.Key != null) pair.Key.enabled = pair.Value;
                }
                finally { Time.timeScale = timeScale; }
            }
        }
    }
}
