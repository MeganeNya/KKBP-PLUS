// EXPORT SCENE: the Studio map and the free Studio items, with their materials, textures,
// lights, ambient light and camera effects, for the Blender importer (kkbridge_blender/studio_scenery.py).
//
// Output folder (escenario/):
//   escena.json   everything except geometry and pixels
//   mallas.bin    vertex and index arrays (little endian), offsets in escena.json
//   texturas/     PNG, exactly as the shaders sample them:
//                 color textures re-encoded to sRGB, data textures raw, normal maps unpacked to RGB
//
// Everything stays in Unity space (left handed, Y up, metres). The importer converts it with the
// same matrix as the KKBridge takes, so the scenario lines up with the characters.
// Items attached to a character are exported as well: the Timeline capture moves them with it, frame by frame.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading;
using Studio;
using UnityEngine;

public static partial class KKBPSceneExport
{
    public const int FormatVersion = 1;
    private static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

    private static readonly string[] ColorProps = { "_Color", "_EmissionColor", "_SpecColor", "_TintColor", "_VignetteColor",
        // Koikatsu's own item shaders (Shader Forge/main_item*, xukmi/MainItem*Plus) and HarvexARC/XRay
        "_Color2", "_Color3", "_ShadowColor", "_SpecularColor", "_LineColor", "_OutlineColor", "_CustomAmbient",
        "_InsideColor", "_RimColor", "_rimcolor",
        // xukmi's KKShadersPlus (MainItemPlus, SkinPlus...): body rim and the skin's overlay colours
        "_KKPRimColor", "_overcolor1", "_overcolor2", "_overcolor3",
        // main_item_studio's pattern colours, UnlitSkyboxTest's added colour
        "_Color1_2", "_Color2_2", "_Color3_2",
        // Koikatsu's own glasses and eye whites (toon_glasses_lod0, toon_eyew_lod0)
        "_Color4", "_shadowcolor", "_BaseColor", "_Emissive_Color" };
    // Vector properties, written raw under "vectores": main_item_studio's pattern placement, main_item's _Clock
    private static readonly string[] VectorProps = { "_Patternuv1", "_Patternuv2", "_Patternuv3", "_Clock",
        // Shader Forge's editor time, added to _Time in main_item_emission's scrolling mask
        "_TimeEditor" };
    private static readonly string[] FloatProps = {
        "_Cutoff", "_Glossiness", "_GlossMapScale", "_SmoothnessTextureChannel", "_Metallic", "_SpecularHighlights",
        "_GlossyReflections", "_BumpScale", "_Parallax", "_OcclusionStrength", "_DetailNormalMapScale", "_UVSec",
        "_Mode", "_SrcBlend", "_DstBlend", "_ZWrite", "_InvFade", "_Cull",
        "_ShadowExtend", "_ShadowExtendAnother", "_AnotherRampFull", "_ambientshadowOFF", "_rimpower", "_rimV",
        "_SpecularPower", "_EmissionIntensity", "_EmissionPower", "_Saturation", "_InsideSize", "_RimSize",
        // Studio's own transparency slider of main_item_studio_alpha/_add items (Timeline animates it)
        "_alpha",
        // xukmi's KKShadersPlus: every switch and value its item and skin shaders read
        "_notusetexspecular", "_UseKKMetal", "_UseRampForSpecular", "_UseRampForLights", "_UseRampForShadows",
        "_UseLightColorSpecular", "_UseDetailRAsSpecularMap", "_DetailBLineG", "_DetailRLineR", "_Alpha",
        "_AlphaOptionCutoff", "_AlphaOptionZWrite", "_CullOption", "_OutlineOn", "_LineWidthS", "_SpeclarHeight",
        "_NormalMapScale", "_SpecularPowerNail", "_linetexon", "_alpha_a", "_alpha_b", "_nip", "_nipsize",
        "_nip_specular", "_tex1mask", "_Reflective", "_ReflectiveBlend", "_ReflectiveMulOrAdd", "_UseMatCapReflection",
        "_Roughness", "_ReflectionVal", "_ReflBlendSrc", "_ReflBlendDst", "_ReflBlendVal", "_UseKKPRim", "_KKPRimSoft",
        "_KKPRimIntensity", "_KKPRimAsDiffuse", "_KKPRimRotateX", "_KKPRimRotateY",
        "_liquidftop", "_liquidfbot", "_liquidbtop", "_liquidbbot", "_liquidface",
        // main_item_studio's patterns and UnlitSkyboxTest's sliding texture (auroras, stars)
        "_patternrotator1", "_patternrotator2", "_patternrotator3", "_patternclamp1", "_patternclamp2",
        "_patternclamp3", "_Uvalue", "_Vvalue", "_UVCoords",
        // Koikatsu's own shaders on Studio items: glasses, clothes (main_alpha, main_opaque2), StandardMDK
        "_RimPower", "_ColorInverse", "_ColorSort", "_outline", "_DetailBLineGA", "_AlphaMaskuv", "_Specular",
        "_LightCancel",
        // main_item_emission's scrolling _AnimationMask; xukmi's emission modes (Vanilla Plus 1.7.2)
        "_UPanner", "_VPanner", "_EmissionMaskMode", "_EmissionKeepCol", "_Smoothness", "_EmissionStrength" };
    // xukmi's FX shaders (xukmi/Effects/*: projectors, colour correction, fog). Read only for those shaders,
    // because "_Tint" is a colour on skyboxes but a float on ColorCorrection.
    private static readonly string[] EffectFloatProps = {
        "_Rotate", "_GammaCorrect", "_Dir", "_Brightness", "_BrightnessR", "_BrightnessG", "_BrightnessB",
        "_Contrast", "_ContrastR", "_ContrastG", "_ContrastB", "_Exposure", "_SaturationR", "_SaturationG",
        "_SaturationB", "_Temperature", "_Tint", "_Density", "_TwoToneDensity", "_TwoToneHardness", "_VignetteFalloff" };
    private static readonly string[] TextureProps = {
        "_MainTex", "_MetallicGlossMap", "_SpecGlossMap", "_BumpMap", "_ParallaxMap", "_OcclusionMap",
        "_EmissionMap", "_DetailMask", "_DetailAlbedoMap", "_DetailNormalMap", "_ColorMask", "_EmissionMask",
        // xukmi's KKShadersPlus
        "_LineMask", "_AnotherRamp", "_NormalMap", "_NormalMapDetail", "_NormalMask", "_AlphaMask",
        "_ReflectionMapCap", "_ReflectMap", "_overtex1", "_overtex2", "_overtex3",
        // xukmi's FX projectors
        "_Texture",
        // main_item_studio's pattern masks
        "_PatternMask1", "_PatternMask2", "_PatternMask3",
        // Koikatsu's hair (main_hair*) and glasses (toon_glasses_lod0)
        "_HairGloss", "_GlassRamp",
        // main_item_emission (the game's glowing items)
        "_AnimationMask", "_BaseMap", "_AlbedoMap", "_Base", "_Emissive_Tex" };
    // How the shader reads each texture: "color" (sRGB rgb), "data" (raw) or "normal" (unpacked).
    private static readonly Dictionary<string, string> Roles = new Dictionary<string, string> {
        { "_BaseMap", "color" }, { "_AlbedoMap", "color" }, { "_Base", "color" }, { "_Emissive_Tex", "color" },
        { "_Matcap", "color" }, { "_Ramp", "color" }, { "_SpecColorTex", "color" },
        { "_MainTex", "color" }, { "_EmissionMap", "color" }, { "_DetailAlbedoMap", "color" }, { "_SpecGlossMap", "color" },
        { "_BumpMap", "normal" }, { "_DetailNormalMap", "normal" },
        { "_NormalMap", "normal" }, { "_NormalMapDetail", "normal" }, { "_ReflectionMapCap", "color" },
        { "_overtex1", "color" }, { "_overtex2", "color" }, { "_overtex3", "color" }, { "_GlassRamp", "color" } };

    private sealed class Context
    {
        public string folder;
        public BinaryWriter bin;
        public Camera camera;
        public readonly Dictionary<int, int> meshes = new Dictionary<int, int>();
        public readonly Dictionary<int, int> materials = new Dictionary<int, int>();
        public readonly Dictionary<string, int> textures = new Dictionary<string, int>();
        public readonly List<string> meshJson = new List<string>();
        public readonly List<string> materialJson = new List<string>();
        public readonly List<string> textureJson = new List<string>();
        public readonly List<string> objectJson = new List<string>();
        public readonly List<string> lightJson = new List<string>();
        public readonly List<string> skipped = new List<string>();
        public readonly List<string> warnings = new List<string>();
        public readonly FileQueue files = new FileQueue();
        public int particles;
        // Timeline: every scene renderer, with what is sampled for it (see Animacion)
        public readonly List<Tracked> tracked = new List<Tracked>();
        public readonly Dictionary<Renderer, Tracked> trackedBy = new Dictionary<Renderer, Tracked>();
        public readonly List<Light> lightObjects = new List<Light>();
        // baked lightmaps the exported objects use, and each Standard-family shader's measured build
        public readonly HashSet<int> lightmapsUsed = new HashSet<int>();
        public readonly Dictionary<int, float> shaderProbe = new Dictionary<int, float>();
    }

    /// <summary>Writes the scenario into folder (created or replaced); job.summary says what went in.
    /// A coroutine: a Timeline animation is played frame by frame (see Animacion), the rest takes one frame.</summary>
    public static IEnumerator Export(string folder, Job job)
    {
        // Sideloader can remap scene IDs between launches. Never use an old numeric
        // ID to load a replacement. Wait for Studio before touching the destination.
        var pendingMap = Singleton<Map>.Instance;
        float mapDeadline = Time.realtimeSinceStartup + 60f;
        while (pendingMap != null && pendingMap.isLoading)
        {
            if (Time.realtimeSinceStartup >= mapDeadline)
                throw new TimeoutException("The map is still loading. Export again when it appears in Studio.");
            job.message = "Waiting for the map to finish loading…";
            yield return null;
            pendingMap = Singleton<Map>.Instance;
        }
        job.message = null;
        var ctx = new Context { folder = folder, camera = Camera.main };
        if (Directory.Exists(folder)) Directory.Delete(folder, true);
        Directory.CreateDirectory(Path.Combine(folder, "texturas"));
        string mapName = "";
        string mapBundle = "";
        bool mapLoaded = false;
        int mapId = Studio.Studio.Instance.sceneInfo.map;
        if (Info.Instance != null && Info.Instance.dicMapLoadInfo.ContainsKey(mapId))
            mapBundle = Info.Instance.dicMapLoadInfo[mapId].bundlePath ?? "";
        string animation = "null";
        int substeps = 1;
        ctx.bin = new BinaryWriter(new FileStream(Path.Combine(folder, "mallas.bin"), FileMode.Create));
        try
        {
            Map map = Singleton<Map>.Instance;
            mapLoaded = map != null && map.mapRoot != null;
            if (mapLoaded) mapName = MapName();
            else if (Studio.Studio.Instance.sceneInfo.map >= 0)
                ctx.warnings.Add("Studio reports a map but its geometry was not loaded. Check the background before exporting again.");
            List<Candidate> candidates = SceneRenderers(ctx, mapName);
            foreach (Candidate c in candidates)
            {
                var tracked = new Tracked(c.renderer);
                ctx.tracked.Add(tracked);
                ctx.trackedBy[c.renderer] = tracked;
            }
            // the exported instant: what shows now, as it shows now
            foreach (Candidate c in candidates)
                if (Visible(c.renderer)) AddRenderer(ctx, c);
            foreach (Light light in Resources.FindObjectsOfTypeAll<Light>())
                if (light.gameObject.scene.name != null) AddLight(ctx, light);

            TimelineControl timeline = TimelineControl.Find();
            if (timeline != null)
            {
                // the game's frame rate, for the physics (median of a few frames: the one above was long)
                var deltas = new List<float>();
                for (int i = 0; i < 9; i++)
                {
                    yield return null;
                    deltas.Add(Time.unscaledDeltaTime);
                }
                deltas.Sort();
                timeline.ChooseSubsteps(candidates, deltas[deltas.Count / 2] > 0f ? 1f / deltas[deltas.Count / 2] : 0f);
                substeps = timeline.substeps;
                bool captured = true;
                IEnumerator capture = timeline.Capture(ctx, job);
                while (true)
                {
                    bool more;
                    try { more = capture.MoveNext(); }
                    catch (Exception error)
                    {
                        Exception cause = error.GetBaseException();
                        ctx.warnings.Add("Timeline animation: " + cause.GetType().Name + " · " + cause.Message);
                        Debug.LogError("Studio Motion · Timeline: " + cause.Message + "\n" + cause.StackTrace);
                        captured = false;
                        break;
                    }
                    if (!more) break;
                    yield return capture.Current;
                }
                if (captured)
                {
                    job.message = "Exporting the objects that Timeline shows later…";
                    foreach (Candidate c in candidates)
                        if (ctx.trackedBy[c.renderer].shown) AddRenderer(ctx, c);
                    try { animation = timeline.Json(ctx); }
                    catch (Exception error) { ctx.warnings.Add("Timeline animation: " + error.Message); }
                }
            }
        }
        finally
        {
            ctx.bin.Close();
            foreach (Tracked t in ctx.tracked) t.Release();
        }

        // before "texturas" is written: the lightmaps add their textures to it
        string lightmaps = LightmapsJson(ctx);
        var json = new StringBuilder();
        json.Append("{\n\"formato\": ").Append(FormatVersion);
        json.Append(",\n\"unity\": ").Append(Str(Application.unityVersion));
        json.Append(",\n\"espacio_color\": ").Append(Str(QualitySettings.activeColorSpace.ToString()));
        json.Append(",\n\"luces_intensidad_lineal\": ").Append(UnityEngine.Rendering.GraphicsSettings.lightsUseLinearIntensity ? "true" : "false");
        json.Append(",\n\"mapa\": {\"id\": ").Append(Studio.Studio.Instance.sceneInfo.map).Append(", \"nombre\": ").Append(Str(mapName))
            .Append(", \"paquete\": ").Append(Str(mapBundle)).Append(", \"cargado\": ").Append(mapLoaded ? "true" : "false").Append("}");
        json.Append(",\n\"tiempo\": ").Append(Num(UnityEngine.Time.timeSinceLevelLoad));   // shaders' _Time.y
        json.Append(",\n\"ambiente\": ").Append(Ambient(ctx));
        json.Append(",\n\"sombreado\": ").Append(ShadingJson(ctx));
        json.Append(",\n\"camara\": ").Append(CameraJson(ctx));
        json.Append(",\n\"objetos\": [\n").Append(String.Join(",\n", ctx.objectJson.ToArray())).Append("\n]");
        json.Append(",\n\"mallas\": [\n").Append(String.Join(",\n", ctx.meshJson.ToArray())).Append("\n]");
        json.Append(",\n\"materiales\": [\n").Append(String.Join(",\n", ctx.materialJson.ToArray())).Append("\n]");
        json.Append(",\n\"texturas\": [\n").Append(String.Join(",\n", ctx.textureJson.ToArray())).Append("\n]");
        json.Append(",\n\"luces\": [\n").Append(String.Join(",\n", ctx.lightJson.ToArray())).Append("\n]");
        json.Append(",\n\"lightmaps\": ").Append(lightmaps);
        json.Append(",\n\"animacion\": ").Append(animation);
        ctx.files.Finish(ctx.warnings);
        json.Append(",\n\"omitidos\": [").Append(String.Join(", ", ctx.skipped.Select(s => Str(s)).ToArray())).Append("]");
        json.Append(",\n\"avisos\": [").Append(String.Join(", ", ctx.warnings.Select(s => Str(s)).ToArray())).Append("]");
        json.Append("\n}\n");
        File.WriteAllText(Path.Combine(folder, "escena.json"), json.ToString(), new UTF8Encoding(false));

        job.summary = ctx.objectJson.Count + " objects, " + ctx.meshJson.Count + " meshes, " + ctx.materialJson.Count + " materials, "
            + ctx.textureJson.Count + " textures, " + ctx.lightJson.Count + " lights, " + ctx.particles + " particles"
            + (ctx.skipped.Count > 0 ? ", " + ctx.skipped.Count + " skipped" : "")
            + (animation != "null" ? ", animation of " + ctx.tracked.Count(t => t.objectIndex >= 0 && t.Animated) + " objects"
                + (substeps > 1 ? " (physics at " + (AnimationFps * substeps) + " FPS)" : "") : "")
            + (ctx.warnings.Count > 0 ? ", " + ctx.warnings.Count + " warnings" : "");
    }

    private struct Candidate
    {
        public Renderer renderer;
        public Transform root;   // the map or the item it belongs to
        public string source, label;
    }

    /// <summary>The map's renderers and those of every Studio item, free or attached to a character, hidden ones too
    /// (Timeline may show them).
    /// An item inside another item counts once.</summary>
    private static List<Candidate> SceneRenderers(Context ctx, string mapName)
    {
        var list = new List<Candidate>();
        var seen = new HashSet<Renderer>();
        Map map = Singleton<Map>.Instance;
        if (map != null && map.mapRoot != null)
            foreach (Renderer renderer in map.mapRoot.GetComponentsInChildren<Renderer>(true))
                if (seen.Add(renderer))
                    list.Add(new Candidate { renderer = renderer, root = map.mapRoot.transform, source = "map", label = mapName });
        // Items attached to a character (to one of its bones) are exported too: the capture samples their
        // world matrix and visibility in every frame, so they follow the character as in the game.
        foreach (ObjectCtrlInfo info in Studio.Studio.Instance.dicObjectCtrl.Values.ToArray())
        {
            OCIItem item = info as OCIItem;
            if (item == null || item.objectItem == null) continue;
            string label = item.treeNodeObject != null ? item.treeNodeObject.textName : item.objectItem.name;
            Transform t = item.objectItem.transform;
            foreach (Renderer renderer in item.objectItem.GetComponentsInChildren<Renderer>(true))
                if (seen.Add(renderer))
                    list.Add(new Candidate { renderer = renderer, root = t, source = "item", label = label });
        }
        // Text Plugin's signs: a TextMesh under a Studio folder "-Text Plugin:<text>", free or in another folder
        // (under an item it came in above). Only the texts: a folder also holds the items and characters put in it.
        foreach (ObjectCtrlInfo info in Studio.Studio.Instance.dicObjectCtrl.Values.ToArray())
        {
            OCIFolder folder = info as OCIFolder;
            if (folder == null || folder.objectItem == null) continue;
            foreach (TextMesh text in folder.objectItem.GetComponentsInChildren<TextMesh>(true))
            {
                Renderer renderer = text.GetComponent<Renderer>();
                if (renderer == null || !seen.Add(renderer)) continue;
                Transform holder = text.transform.parent != null ? text.transform.parent : text.transform;
                list.Add(new Candidate { renderer = renderer, root = text.transform, source = "item", label = holder.name });
            }
        }
        return list;
    }

    private static bool Visible(Renderer renderer)
    {
        return renderer != null && renderer.enabled && renderer.gameObject.activeInHierarchy;
    }

    /// <summary>Where the importer places the object: skinned meshes are baked without scale.</summary>
    private static Matrix4x4 WorldOf(Renderer renderer)
    {
        Transform t = renderer.transform;
        return renderer is SkinnedMeshRenderer ? Matrix4x4.TRS(t.position, t.rotation, Vector3.one) : t.localToWorldMatrix;
    }

    private static string MapName()
    {
        try
        {
            int id = Studio.Studio.Instance.sceneInfo.map;
            var info = Info.Instance;
            if (info != null && info.dicMapLoadInfo.ContainsKey(id)) return info.dicMapLoadInfo[id].name;
        }
        catch (Exception) { }
        return "Map";
    }

    // ---------------------------------------------------------------- objects and meshes

    /// <summary>Exports one renderer (once). Called for what shows at the exported instant, and after the
    /// Timeline capture for what is hidden now but shows in some frame: a skinned one then takes the shape
    /// it has when it first shows.</summary>
    private static void AddRenderer(Context ctx, Candidate candidate)
    {
        Renderer renderer = candidate.renderer;
        string source = candidate.source, label = candidate.label;
        Tracked tracked;
        ctx.trackedBy.TryGetValue(renderer, out tracked);
        if (renderer == null || (tracked != null && tracked.added)) return;
        if (tracked != null) tracked.added = true;
        bool visible = Visible(renderer);
        Mesh baked = null;
        try
        {
            var particles = renderer as ParticleSystemRenderer;
            if (particles != null) { AddParticles(ctx, particles, source, label); return; }
            Mesh mesh = null;
            Matrix4x4 world = WorldOf(renderer);
            var skinned = renderer as SkinnedMeshRenderer;
            if (skinned != null)
            {
                if (tracked != null && !visible && tracked.firstShown != null) mesh = tracked.firstShown;
                else
                {
                    mesh = baked = new Mesh();
                    skinned.BakeMesh(mesh);
                }
            }
            else
            {
                var filter = renderer.GetComponent<MeshFilter>();
                if (filter != null) mesh = filter.sharedMesh;
                else if (renderer.GetComponent<TextMesh>() != null)
                {
                    mesh = baked = TextMeshMesh(renderer);
                    if (mesh == null) { ctx.warnings.Add(label + "/" + renderer.name + ": text without a mesh"); return; }
                }
            }
            if (mesh == null) return;
            if (!mesh.isReadable) { ctx.warnings.Add(label + "/" + renderer.name + ": mesh not readable"); return; }
            int meshIndex = AddMesh(ctx, mesh, skinned != null || baked != null);
            var materials = new List<string>();
            foreach (Material material in renderer.sharedMaterials)
                materials.Add(material == null ? "-1" : AddMaterial(ctx, material).ToString(Inv));
            if (tracked != null)
            {
                tracked.objectIndex = ctx.objectJson.Count;
                tracked.vertices = mesh.vertexCount;
                // the shape written here: a change from it in any frame is a deformation
                if (skinned != null && tracked.last == null) tracked.last = mesh.vertices;
            }
            ctx.objectJson.Add("{\"nombre\": " + Str(renderer.name) + ", \"ruta\": " + Str(PathOf(renderer.transform))
                + ", \"origen\": " + Str(source) + ", \"grupo\": " + Str(label)
                + ", \"tipo\": " + Str(renderer.GetType().Name) + ", \"malla\": " + meshIndex
                + ", \"materiales\": [" + String.Join(", ", materials.ToArray()) + "]"
                + ", \"sombras\": " + Str(renderer.shadowCastingMode.ToString())
                + ", \"recibe_sombras\": " + (renderer.receiveShadows ? "true" : "false")
                + ", \"capa\": " + renderer.gameObject.layer + (visible ? "" : ", \"visible\": false")
                + LightmapJson(ctx, renderer)
                + ", \"mundo\": " + Mat(world) + "}");
        }
        catch (Exception error)
        {
            ctx.warnings.Add(label + "/" + renderer.name + ": " + error.Message);
        }
        finally
        {
            if (baked != null) UnityEngine.Object.Destroy(baked);
        }
    }

    /// <summary>A TextMesh (Text Plugin's signs) draws a mesh Unity builds and keeps hidden, with no MeshFilter: the
    /// hidden readable mesh whose bounds, placed by the renderer's transform, are the renderer's bounds. Returns a
    /// copy without the trailing vertices no triangle uses (Unity leaves 4 there, with NaN UVs).</summary>
    private static Mesh TextMeshMesh(Renderer renderer)
    {
        Matrix4x4 world = renderer.transform.localToWorldMatrix;
        Bounds want = renderer.bounds;
        foreach (Mesh candidate in Resources.FindObjectsOfTypeAll<Mesh>())
        {
            if (candidate == null || candidate.hideFlags != HideFlags.HideAndDontSave || candidate.vertexCount == 0
                || !candidate.isReadable || candidate.subMeshCount < 1) continue;
            Bounds local = candidate.bounds;
            Vector3 min = new Vector3(float.MaxValue, float.MaxValue, float.MaxValue), max = -min;
            for (int i = 0; i < 8; i++)
            {
                Vector3 corner = local.center + Vector3.Scale(local.extents,
                    new Vector3((i & 1) == 0 ? -1f : 1f, (i & 2) == 0 ? -1f : 1f, (i & 4) == 0 ? -1f : 1f));
                Vector3 point = world.MultiplyPoint3x4(corner);
                min = Vector3.Min(min, point);
                max = Vector3.Max(max, point);
            }
            if ((min - want.min).sqrMagnitude > 1e-9f || (max - want.max).sqrMagnitude > 1e-9f) continue;
            int used = 0;
            var triangles = new List<int[]>();
            for (int sub = 0; sub < candidate.subMeshCount; sub++)
            {
                int[] list = candidate.GetTriangles(sub);
                foreach (int index in list) used = Math.Max(used, index + 1);
                triangles.Add(list);
            }
            var copy = new Mesh();
            copy.name = "TextMesh";
            copy.vertices = Prefix(candidate.vertices, used);
            Vector2[] uv = candidate.uv;
            if (uv != null && uv.Length >= used) copy.uv = Prefix(uv, used);
            Color32[] colors = candidate.colors32;
            if (colors != null && colors.Length >= used) copy.colors32 = Prefix(colors, used);
            copy.subMeshCount = triangles.Count;
            for (int sub = 0; sub < triangles.Count; sub++) copy.SetTriangles(triangles[sub], sub);
            return copy;
        }
        return null;
    }

    private static T[] Prefix<T>(T[] values, int count)
    {
        var result = new T[count];
        Array.Copy(values, result, count);
        return result;
    }

    /// <summary>A character's materials for Blender's Original mode (kkbridge_blender/character_shaders.py):
    /// every renderer of the character (hidden ones too: Timeline may show them), by path from the
    /// character's root as KKBP writes SMRPath, with its layer and materials; materials and textures in
    /// escena.json's format, so Blender draws them with the same shader copies as the scenario.
    /// Writes folder/materiales.json and folder/texturas/. Returns the number of renderers.</summary>
    public static int ExportCharacterMaterials(ChaControl character, string folder, string name, List<string> warnings)
    {
        if (Directory.Exists(folder)) Directory.Delete(folder, true);
        Directory.CreateDirectory(Path.Combine(folder, "texturas"));
        var ctx = new Context { folder = folder };
        var renderers = new List<string>();
        Transform root = character.transform;
        foreach (Renderer renderer in character.GetComponentsInChildren<Renderer>(true))
        {
            if (!(renderer is SkinnedMeshRenderer) && !(renderer is MeshRenderer)) continue;
            var materials = new List<string>();
            foreach (Material material in renderer.sharedMaterials)
                materials.Add(material == null ? "-1" : AddMaterial(ctx, material).ToString(Inv));
            var parts = new List<string>();
            for (Transform t = renderer.transform; t != null; t = t.parent)
            {
                parts.Insert(0, t.name);
                if (t == root) break;
            }
            renderers.Add("{\"ruta\": " + Str("/" + String.Join("/", parts.ToArray())) + ", \"capa\": " + renderer.gameObject.layer
                + ", \"sombras\": " + Str(renderer.shadowCastingMode.ToString())
                + ", \"recibe_sombras\": " + (renderer.receiveShadows ? "true" : "false")
                + (Visible(renderer) ? "" : ", \"visible\": false")
                + ", \"materiales\": [" + String.Join(", ", materials.ToArray()) + "]}");
        }
        ctx.files.Finish(ctx.warnings);
        var json = new StringBuilder();
        json.Append("{\"formato\": \"KKBridgePersonajeMateriales\", \"version\": 1, \"personaje\": ").Append(Str(name));
        json.Append(", \"raiz\": ").Append(Str(root.name)).Append(",\n\"renderers\": [\n");
        json.Append(String.Join(",\n", renderers.ToArray())).Append("],\n\"materiales\": [\n");
        json.Append(String.Join(",\n", ctx.materialJson.ToArray())).Append("],\n\"texturas\": [\n");
        json.Append(String.Join(",\n", ctx.textureJson.ToArray())).Append("],\n\"avisos\": [");
        json.Append(String.Join(", ", ctx.warnings.Select(w => Str(w)).ToArray())).Append("]}\n");
        File.WriteAllText(Path.Combine(folder, "materiales.json"), json.ToString(), new UTF8Encoding(false));
        foreach (string warning in ctx.warnings) warnings.Add(name + ": " + warning);
        return renderers.Count;
    }

    private static string PathOf(Transform t)
    {
        var parts = new List<string>();
        for (; t != null; t = t.parent) parts.Insert(0, t.name);
        return String.Join("/", parts.ToArray());
    }

    private static int AddMesh(Context ctx, Mesh mesh, bool unique)
    {
        int key = mesh.GetInstanceID();
        int index;
        if (!unique && ctx.meshes.TryGetValue(key, out index)) return index;
        index = ctx.meshJson.Count;
        if (!unique) ctx.meshes[key] = index;

        var json = new StringBuilder();
        json.Append("{\"nombre\": ").Append(Str(mesh.name)).Append(", \"vertices\": ").Append(mesh.vertexCount);
        Vector3[] positions = mesh.vertices;
        json.Append(", \"posiciones\": ").Append(WriteVectors(ctx, positions));
        Vector3[] normals = mesh.normals;
        if (normals != null && normals.Length == positions.Length) json.Append(", \"normales\": ").Append(WriteVectors(ctx, normals));
        Vector2[] uv = mesh.uv;
        if (uv != null && uv.Length == positions.Length) json.Append(", \"uv0\": ").Append(WriteUV(ctx, uv));
        Vector2[] uv2 = mesh.uv2;
        if (uv2 != null && uv2.Length == positions.Length) json.Append(", \"uv1\": ").Append(WriteUV(ctx, uv2));
        // TEXCOORD2 and 3: Koikatsu's skin shaders lay their second and third colour layers on them
        Vector2[] uv3 = mesh.uv3;
        if (uv3 != null && uv3.Length == positions.Length) json.Append(", \"uv2\": ").Append(WriteUV(ctx, uv3));
        Vector2[] uv4 = mesh.uv4;
        if (uv4 != null && uv4.Length == positions.Length) json.Append(", \"uv3\": ").Append(WriteUV(ctx, uv4));
        Color32[] colors = mesh.colors32;
        if (colors != null && colors.Length == positions.Length)
        {
            long offset = ctx.bin.BaseStream.Position;
            foreach (Color32 c in colors) { ctx.bin.Write(c.r); ctx.bin.Write(c.g); ctx.bin.Write(c.b); ctx.bin.Write(c.a); }
            json.Append(", \"colores\": ").Append(offset);
        }
        var submeshes = new List<string>();
        for (int i = 0; i < mesh.subMeshCount; i++)
        {
            if (mesh.GetTopology(i) != MeshTopology.Triangles) { submeshes.Add("null"); continue; }
            int[] triangles = mesh.GetTriangles(i);
            long offset = ctx.bin.BaseStream.Position;
            foreach (int v in triangles) ctx.bin.Write(v);
            submeshes.Add("[" + offset + ", " + triangles.Length + "]");
        }
        json.Append(", \"submallas\": [").Append(String.Join(", ", submeshes.ToArray())).Append("]}");
        ctx.meshJson.Add(json.ToString());
        return index;
    }

    private static long WriteVectors(Context ctx, Vector3[] values)
    {
        long offset = ctx.bin.BaseStream.Position;
        foreach (Vector3 v in values) { ctx.bin.Write(v.x); ctx.bin.Write(v.y); ctx.bin.Write(v.z); }
        return offset;
    }

    private static long WriteUV(Context ctx, Vector2[] values)
    {
        long offset = ctx.bin.BaseStream.Position;
        foreach (Vector2 v in values) { ctx.bin.Write(v.x); ctx.bin.Write(v.y); }
        return offset;
    }

    // Particles become a still: one camera-facing quad per live particle, as the main camera sees it now.
    private static void AddParticles(Context ctx, ParticleSystemRenderer renderer, string source, string label)
    {
        var system = renderer.GetComponent<ParticleSystem>();
        if (system == null || ctx.camera == null) return;
        var live = new ParticleSystem.Particle[system.particleCount];
        int count = system.GetParticles(live);
        if (count == 0) return;
        // Hierarchy and Local scaling also scale the particles' size, in either simulation space.
        ParticleSystemScalingMode scaling = system.main.scalingMode;
        float scale = scaling == ParticleSystemScalingMode.Hierarchy ? system.transform.lossyScale.x
            : scaling == ParticleSystemScalingMode.Local ? system.transform.localScale.x : 1f;
        // Local simulation space: Unity draws the particles with the transform scaled as the scaling mode
        // says (Shape: no scale at all, so a flattened item keeps its smoke round). Measured on Smoke5,
        // scale (0.5, 0.5, 0) in Shape mode.
        Transform t = system.transform;
        Matrix4x4 local = scaling == ParticleSystemScalingMode.Hierarchy ? t.localToWorldMatrix
            : Matrix4x4.TRS(t.position, t.rotation, scaling == ParticleSystemScalingMode.Local ? t.localScale : Vector3.one);
        bool localSpace = system.main.simulationSpace == ParticleSystemSimulationSpace.Local;
        Vector3 eye = ctx.camera.transform.position;
        Vector3 right = ctx.camera.transform.right, up = ctx.camera.transform.up, forward = ctx.camera.transform.forward;
        // On screen a particle is at most maxParticleSize (at least minParticleSize) of the viewport's
        // width at its depth: big smoke right in front of the camera is shrunk a lot. Measured against
        // CharaStudio's own render of Smoke5: 0.015 RMS error, 14 times too bright without it.
        float tanHalf = Mathf.Tan(ctx.camera.fieldOfView * 0.5f * Mathf.Deg2Rad);
        float widthPerDepth = 2f * tanHalf * ctx.camera.aspect;
        if (system.trails.enabled && renderer.trailMaterial != null)
            AddTrails(ctx, renderer, system, live, count, local, localSpace, scale, source, label);
        // Render mode None draws no particles, only their trails (Trails2: rising lines of light)
        if (renderer.renderMode == ParticleSystemRenderMode.None) return;
        bool billboard = renderer.renderMode != ParticleSystemRenderMode.Mesh;
        var sheet = system.textureSheetAnimation;
        int tilesX = sheet.enabled ? Math.Max(1, sheet.numTilesX) : 1, tilesY = sheet.enabled ? Math.Max(1, sheet.numTilesY) : 1;

        var positions = new List<Vector3>(); var uvs = new List<Vector2>(); var colors = new List<Color32>(); var triangles = new List<int>();
        for (int i = 0; i < count; i++)
        {
            ParticleSystem.Particle p = live[i];
            Vector3 center = localSpace ? local.MultiplyPoint3x4(p.position) : p.position;
            float size = p.GetCurrentSize(system) * scale;
            if (billboard && !ctx.camera.orthographic)
            {
                float width = Mathf.Max(Vector3.Dot(center - eye, forward), 1e-3f) * widthPerDepth;
                size = Mathf.Clamp(size, renderer.minParticleSize * width, Mathf.Max(renderer.maxParticleSize, renderer.minParticleSize) * width);
            }
            float angle = -p.rotation * Mathf.Deg2Rad;
            Vector3 a = (right * Mathf.Cos(angle) + up * Mathf.Sin(angle)) * size * 0.5f;
            Vector3 b = Vector3.Cross(forward, a);
            if (renderer.renderMode == ParticleSystemRenderMode.Stretch)
            {
                // Unity 5.6 measured on offscreen quads: U=0 at the particle's
                // head, U=1 at its tail. The length is in 3D, the width stays
                // in the view plane perpendicular to the projected velocity.
                Vector3 velocity = localSpace ? local.MultiplyVector(p.velocity) : p.velocity;
                Vector3 ray = ctx.camera.orthographic ? forward : center - eye;
                Vector3 side = Vector3.Cross(velocity, ray);
                side = (side - forward * Vector3.Dot(side, forward)).normalized;
                Vector3 direction = velocity.normalized;
                float length = size * renderer.lengthScale + velocity.magnitude * renderer.velocityScale;
                a = direction * (-0.5f * length);
                b = side * (0.5f * size);
                center += a + direction * (renderer.pivot.y * size) + b * (renderer.pivot.x * size);
            }
            int frame = 0;
            if (sheet.enabled)
            {
                float age = 1f - p.remainingLifetime / Math.Max(p.startLifetime, 1e-4f);
                float curve;
                try { curve = sheet.frameOverTime.Evaluate(age); } catch (Exception) { curve = sheet.frameOverTime.constant; }
                int frames = sheet.animation == ParticleSystemAnimationType.SingleRow ? tilesX : tilesX * tilesY;
                frame = Mathf.Clamp(Mathf.FloorToInt(curve * frames * Math.Max(1f, sheet.cycleCount)) % frames, 0, frames - 1);
                if (sheet.animation == ParticleSystemAnimationType.SingleRow) frame += (sheet.useRandomRow ? 0 : sheet.rowIndex) * tilesX;
            }
            float u0 = (frame % tilesX) / (float)tilesX, v1 = 1f - (frame / tilesX) / (float)tilesY;
            float u1 = u0 + 1f / tilesX, v0 = v1 - 1f / tilesY;
            int start = positions.Count;
            positions.Add(center - a - b); uvs.Add(new Vector2(u0, v0));
            positions.Add(center + a - b); uvs.Add(new Vector2(u1, v0));
            positions.Add(center + a + b); uvs.Add(new Vector2(u1, v1));
            positions.Add(center - a + b); uvs.Add(new Vector2(u0, v1));
            Color32 color = p.GetCurrentColor(system);
            for (int k = 0; k < 4; k++) colors.Add(color);
            triangles.AddRange(new[] { start, start + 2, start + 1, start, start + 3, start + 2 });
        }
        var mesh = new Mesh { name = renderer.name + " (particles)" };
        mesh.vertices = positions.ToArray(); mesh.uv = uvs.ToArray(); mesh.colors32 = colors.ToArray();
        mesh.triangles = triangles.ToArray();
        int meshIndex = AddMesh(ctx, mesh, true);
        UnityEngine.Object.Destroy(mesh);
        int material = renderer.sharedMaterial != null ? AddMaterial(ctx, renderer.sharedMaterial) : -1;
        ctx.particles += count;
        ctx.objectJson.Add("{\"nombre\": " + Str(renderer.name) + ", \"ruta\": " + Str(PathOf(renderer.transform))
            + ", \"origen\": " + Str(source) + ", \"grupo\": " + Str(label) + ", \"tipo\": \"Particulas\""
            + ", \"malla\": " + meshIndex + ", \"materiales\": [" + material + "], \"sombras\": \"Off\", \"recibe_sombras\": false"
            + ", \"capa\": " + renderer.gameObject.layer + ", \"mundo\": " + Mat(Matrix4x4.identity)
            + ", \"particulas\": {\"escala\": " + Num(scale) + ", \"modo_escala\": " + Str(scaling.ToString())
            + ", \"espacio\": " + Str(system.main.simulationSpace.ToString())
            + ", \"render\": " + Str(renderer.renderMode.ToString()) + "}}");
    }

    // ---------------------------------------------------------------- materials and textures

    private static int AddMaterial(Context ctx, Material material)
    {
        int key = material.GetInstanceID();
        int index;
        if (ctx.materials.TryGetValue(key, out index)) return index;
        index = ctx.materialJson.Count;
        ctx.materials[key] = index;
        var json = new StringBuilder();
        json.Append("{\"nombre\": ").Append(Str(material.name)).Append(", \"shader\": ").Append(Str(material.shader.name));
        json.Append(", \"cola\": ").Append(material.renderQueue);
        if (material.shader.name.StartsWith("Standard", StringComparison.Ordinal))
            json.Append(", \"prueba_difusa\": ").Append(Num(StandardDiffuse(ctx, material.shader)));
        json.Append(", \"palabras\": [").Append(String.Join(", ", material.shaderKeywords.Select(k => Str(k)).ToArray())).Append("]");
        var colors = Properties.Names(material, 0).Select(n => Str(n) + ": " + Col(material.GetColor(n))).ToArray();
        json.Append(", \"colores\": {").Append(String.Join(", ", colors)).Append("}");
        var floats = Properties.Names(material, 1).Select(n => Str(n) + ": " + Num(material.GetFloat(n))).ToArray();
        json.Append(", \"valores\": {").Append(String.Join(", ", floats)).Append("}");
        var vectors = Properties.Names(material, 2).Select(n => {
            Vector4 v = material.GetVector(n);
            return Str(n) + ": [" + Num(v.x) + ", " + Num(v.y) + ", " + Num(v.z) + ", " + Num(v.w) + "]"; }).ToArray();
        json.Append(", \"vectores\": {").Append(String.Join(", ", vectors)).Append("}");
        var textures = new List<string>();
        var empty = new List<string>();   // tiling of the empty slots: Standard's detail maps use _DetailAlbedoMap's
        foreach (string name in Properties.Names(material, 3))
        {
            Texture texture = material.GetTexture(name);
            if (texture == null)
            {
                Vector2 tiling = material.GetTextureScale(name), shift = material.GetTextureOffset(name);
                if (tiling != Vector2.one || shift != Vector2.zero)
                    empty.Add(Str(name) + ": {\"escala\": [" + Num(tiling.x) + ", " + Num(tiling.y)
                        + "], \"desplazamiento\": [" + Num(shift.x) + ", " + Num(shift.y) + "]}");
                continue;
            }
            if (material.shader.name == "Skybox/Cubemap" && name == "_Tex" && texture is Cubemap)
            {
                string sky = SkyStrip(ctx, material, (Cubemap)texture, index);
                if (sky != null) json.Append(", \"cielo_cubo\": ").Append(Str(sky));
                continue;
            }
            string role;
            if (!Roles.TryGetValue(name, out role)) role = Properties.TextureRole(name);
            int tex = AddTexture(ctx, texture, role);
            if (tex < 0) continue;
            Vector2 scale = material.GetTextureScale(name), offset = material.GetTextureOffset(name);
            textures.Add(Str(name) + ": {\"textura\": " + tex + ", \"escala\": [" + Num(scale.x) + ", " + Num(scale.y)
                + "], \"desplazamiento\": [" + Num(offset.x) + ", " + Num(offset.y) + "]}");
        }
        json.Append(", \"texturas\": {").Append(String.Join(", ", textures.ToArray())).Append("}");
        json.Append(", \"texturas_vacias\": {").Append(String.Join(", ", empty.ToArray())).Append("}}");
        ctx.materialJson.Add(json.ToString());
        return index;
    }

    /// <summary>A mesh using Skybox/Cubemap reads object-local directions. Render just its material down
    /// the six axes in linear HDR. Unity applies the texture's HDR decode, exposure, tint and rotation.
    /// This is separate from ReflectionProbe.defaultTexture, which can be an entirely different sky.</summary>
    private static string SkyStrip(Context ctx, Material material, Cubemap cube, int index)
    {
        string file = "texturas/cielo_" + index.ToString("000", Inv) + ".exr";
        int size = Math.Min(cube.width, Math.Min(1024, SystemInfo.maxTextureSize / 6));
        if (size <= 0) return null;
        GameObject eye = null;
        Camera camera = null;
        Texture2D strip = null;
        RenderTexture target = null;
        RenderTexture previous = RenderTexture.active;
        try
        {
            eye = new GameObject("KKBP sky probe");
            eye.hideFlags = HideFlags.HideAndDontSave;
            camera = eye.AddComponent<Camera>();
            camera.enabled = false;
            camera.clearFlags = CameraClearFlags.Skybox;
            camera.cullingMask = 0;
            camera.fieldOfView = 90f;
            camera.aspect = 1f;
            camera.renderingPath = RenderingPath.Forward;
            camera.allowHDR = true;
            eye.AddComponent<Skybox>().material = material;
            target = RenderTexture.GetTemporary(size, size, 24, RenderTextureFormat.ARGBHalf, RenderTextureReadWrite.Linear);
            camera.targetTexture = target;
            strip = new Texture2D(6 * size, size, TextureFormat.RGBAHalf, false, true);
            Vector3[] forward = { Vector3.right, Vector3.left, Vector3.up, Vector3.down, Vector3.forward, Vector3.back };
            Vector3[] up = { Vector3.up, Vector3.up, Vector3.back, Vector3.forward, Vector3.up, Vector3.up };
            for (int face = 0; face < 6; face++)
            {
                camera.transform.rotation = Quaternion.LookRotation(forward[face], up[face]);
                camera.Render();
                RenderTexture.active = target;
                strip.ReadPixels(new Rect(0, 0, size, size), face * size, 0);
            }
            strip.Apply();
            File.WriteAllBytes(Path.Combine(ctx.folder, file), strip.EncodeToEXR(Texture2D.EXRFlags.None));
            return file;
        }
        catch (Exception e)
        {
            ctx.warnings.Add("sky " + cube.name + ": " + e.Message);
            return null;
        }
        finally
        {
            if (camera != null) camera.targetTexture = null;
            RenderTexture.active = previous;
            if (target != null) RenderTexture.ReleaseTemporary(target);
            if (strip != null) UnityEngine.Object.Destroy(strip);
            if (eye != null) UnityEngine.Object.Destroy(eye);
        }
    }

    private static int AddTexture(Context ctx, Texture texture, string role)
    {
        string key = texture.GetInstanceID() + ":" + role;
        int index;
        if (ctx.textures.TryGetValue(key, out index)) return index;
        if (!(texture is Texture2D) && !(texture is RenderTexture)) { ctx.warnings.Add(texture.name + ": texture type cannot be exported"); return -1; }
        index = ctx.textureJson.Count;
        ctx.textures[key] = index;
        string file = index.ToString("000", Inv) + "_" + SafeName(texture.name) + (role == "color" ? "" : "_" + role) + ".png";
        bool alpha = false;
        try
        {
            Texture2D copy = ReadTexture(texture, role != "color");
            if (role == "normal") UnpackNormals(copy);
            else alpha = HasAlpha(copy.GetPixels32());
            ctx.files.Write(Path.Combine(Path.Combine(ctx.folder, "texturas"), file), copy.EncodeToPNG());
            UnityEngine.Object.Destroy(copy);
        }
        catch (Exception error)
        {
            ctx.warnings.Add(texture.name + ": " + error.Message);
        }
        ctx.textureJson.Add("{\"nombre\": " + Str(texture.name) + ", \"archivo\": " + Str("texturas/" + file)
            + ", \"uso\": " + Str(role) + ", \"ancho\": " + texture.width + ", \"alto\": " + texture.height
            + ", \"alfa\": " + (alpha ? "true" : "false") + ", \"repetir\": " + Str(texture.wrapMode.ToString())
            + ", \"filtro\": " + Str(texture.filterMode.ToString()) + "}");
        return index;
    }

    // Draws the texture through the GPU, so the bytes are what the shader samples:
    // colour textures re-encoded to sRGB (as Blender expects), data textures raw.
    public static Texture2D ReadTexture(Texture texture, bool linear)
    {
        int width = texture.width, height = texture.height;
        RenderTexture target = RenderTexture.GetTemporary(width, height, 0, RenderTextureFormat.ARGB32,
            linear ? RenderTextureReadWrite.Linear : RenderTextureReadWrite.sRGB);
        RenderTexture previous = RenderTexture.active;
        Graphics.Blit(texture, target);
        RenderTexture.active = target;
        var copy = new Texture2D(width, height, TextureFormat.ARGB32, false, linear);
        copy.ReadPixels(new Rect(0, 0, width, height), 0, 0);
        copy.Apply();
        RenderTexture.active = previous;
        RenderTexture.ReleaseTemporary(target);
        return copy;
    }

    // Unity 5.6 stores normal maps as DXT5nm, x in red and alpha, y in green, and its Standard shader
    // reads them with UnpackNormalDXT5nm: x from alpha alone (r * a, the 2017+ unpack, would give x^2).
    private static void UnpackNormals(Texture2D texture)
    {
        if (normalZ == null)
        {
            var table = new byte[65536];   // z for each pair of x and y: one square root per pixel took a second per character
            for (int i = 0; i < table.Length; i++)
            {
                float x = (i >> 8) / 255f * 2f - 1f, y = (i & 255) / 255f * 2f - 1f;
                table[i] = (byte)Mathf.RoundToInt((Mathf.Sqrt(Mathf.Max(0f, 1f - x * x - y * y)) * 0.5f + 0.5f) * 255f);
            }
            normalZ = table;
        }
        Color32[] pixels = texture.GetPixels32();
        for (int i = 0; i < pixels.Length; i++)
        {
            byte x = pixels[i].a, y = pixels[i].g;
            pixels[i].r = x;
            pixels[i].b = normalZ[x << 8 | y];
            pixels[i].a = 255;
        }
        texture.SetPixels32(pixels);
        texture.Apply();
    }

    private static byte[] normalZ;

    private static bool HasAlpha(Color32[] pixels)
    {
        for (int i = 0; i < pixels.Length; i++) if (pixels[i].a < 250) return true;
        return false;
    }

    /// <summary>Writes the pictures from other threads while the game encodes the next one.</summary>
    private sealed class FileQueue
    {
        private const int Most = 8;   // files in memory
        private readonly List<string> errors = new List<string>();
        private int pending;

        public void Write(string path, byte[] data)
        {
            lock (errors)
            {
                while (pending >= Most) Monitor.Wait(errors);
                pending++;
            }
            ThreadPool.QueueUserWorkItem(unused =>
            {
                string error = null;
                try { File.WriteAllBytes(path, data); }
                catch (Exception e) { error = Path.GetFileName(path) + ": " + e.Message; }
                lock (errors)
                {
                    if (error != null) errors.Add(error);
                    pending--;
                    Monitor.PulseAll(errors);
                }
            });
        }

        /// <summary>Waits until every file is on the disk.</summary>
        public void Finish(List<string> warnings)
        {
            lock (errors)
            {
                while (pending > 0) Monitor.Wait(errors);
                warnings.AddRange(errors);
                errors.Clear();
            }
        }
    }

    // Unity 5.6 has no API for the trail mesh, so it is rebuilt: each particle's path over the trail's
    // lifetime, a camera-facing ribbon of the trail's width with a point every minVertexDistance, each
    // segment the whole texture (RepeatPerSegment), the particle's current colour. Straight paths: the
    // velocity is the particle's own plus a constant Velocity over Lifetime (other curves: their value now).
    private static void AddTrails(Context ctx, ParticleSystemRenderer renderer, ParticleSystem system,
        ParticleSystem.Particle[] live, int count, Matrix4x4 local, bool localSpace, float scale, string source, string label)
    {
        var trails = system.trails;
        float trailLife = trails.lifetime.mode == ParticleSystemCurveMode.Constant ? trails.lifetime.constant : trails.lifetime.constantMax;
        float spacing = Mathf.Max(trails.minVertexDistance, 1e-3f);
        float widthBase = trails.widthOverTrail.mode == ParticleSystemCurveMode.Constant ? trails.widthOverTrail.constant
            : trails.widthOverTrail.Evaluate(0f);
        Color trailColor = trails.colorOverTrail.color * trails.colorOverLifetime.color;
        Vector3 extra = Vector3.zero;
        var vol = system.velocityOverLifetime;
        if (vol.enabled)
        {
            extra = new Vector3(vol.x.Evaluate(0f), vol.y.Evaluate(0f), vol.z.Evaluate(0f));
            bool volLocal = vol.space == ParticleSystemSimulationSpace.Local;
            if (volLocal && !localSpace) extra = system.transform.TransformDirection(extra);
            else if (!volLocal && localSpace) extra = system.transform.InverseTransformDirection(extra);
        }
        Vector3 eye = ctx.camera.transform.position;
        var positions = new List<Vector3>(); var uvs = new List<Vector2>(); var colors = new List<Color32>(); var triangles = new List<int>();
        for (int i = 0; i < count; i++)
        {
            ParticleSystem.Particle p = live[i];
            float age = Mathf.Max(0f, p.startLifetime - p.remainingLifetime);
            float span = Mathf.Min(age, trailLife * p.startLifetime);
            Vector3 velocity = p.velocity + extra;
            Vector3 head = p.position, tail = head - velocity * span;
            float length = Vector3.Distance(head, tail);
            if (length < 1e-4f) continue;
            float width = widthBase * (trails.sizeAffectsWidth ? p.GetCurrentSize(system) * scale : 1f);
            Color color = trailColor;
            if (trails.inheritParticleColor) color *= (Color)p.GetCurrentColor(system);
            var points = new List<Vector3>();
            for (float d = 0f; d < length; d += spacing) points.Add(Vector3.Lerp(tail, head, d / length));
            points.Add(head);
            for (int k = 0; k + 1 < points.Count; k++)
            {
                Vector3 a = localSpace ? local.MultiplyPoint3x4(points[k]) : points[k];
                Vector3 b = localSpace ? local.MultiplyPoint3x4(points[k + 1]) : points[k + 1];
                Vector3 side = Vector3.Cross(b - a, eye - (a + b) * 0.5f);
                if (side.sqrMagnitude < 1e-12f) continue;
                side = side.normalized * width * 0.5f;
                int start = positions.Count;
                positions.Add(a - side); uvs.Add(new Vector2(0f, 0f));
                positions.Add(a + side); uvs.Add(new Vector2(0f, 1f));
                positions.Add(b + side); uvs.Add(new Vector2(1f, 1f));
                positions.Add(b - side); uvs.Add(new Vector2(1f, 0f));
                for (int c = 0; c < 4; c++) colors.Add(color);
                triangles.AddRange(new[] { start, start + 1, start + 2, start, start + 2, start + 3 });
            }
        }
        if (positions.Count == 0) return;
        var mesh = new Mesh { name = renderer.name + " (trails)" };
        mesh.vertices = positions.ToArray(); mesh.uv = uvs.ToArray(); mesh.colors32 = colors.ToArray();
        mesh.triangles = triangles.ToArray();
        int meshIndex = AddMesh(ctx, mesh, true);
        UnityEngine.Object.Destroy(mesh);
        int material = AddMaterial(ctx, renderer.trailMaterial);
        ctx.objectJson.Add("{\"nombre\": " + Str(renderer.name + " (trails)") + ", \"ruta\": " + Str(PathOf(renderer.transform))
            + ", \"origen\": " + Str(source) + ", \"grupo\": " + Str(label) + ", \"tipo\": \"Particulas\""
            + ", \"malla\": " + meshIndex + ", \"materiales\": [" + material + "], \"sombras\": \"Off\", \"recibe_sombras\": false"
            + ", \"capa\": " + renderer.gameObject.layer + ", \"mundo\": " + Mat(Matrix4x4.identity)
            + ", \"particulas\": {\"escala\": " + Num(scale) + ", \"modo_escala\": " + Str(system.main.scalingMode.ToString())
            + ", \"espacio\": " + Str(system.main.simulationSpace.ToString()) + ", \"render\": \"Estela\"}}");
    }

    // ---------------------------------------------------------------- lights, ambient, camera

    private static void AddLight(Context ctx, Light light)
    {
        ctx.lightObjects.Add(light);
        string group = light.transform.parent != null ? light.transform.parent.name : "";
        ctx.lightJson.Add("{\"nombre\": " + Str(light.name) + ", \"ruta\": " + Str(PathOf(light.transform))
            + ", \"activa\": " + (light.enabled && light.gameObject.activeInHierarchy ? "true" : "false")
            + ", \"tipo\": " + Str(light.type.ToString()) + ", \"color\": " + Col(light.color)
            + ", \"intensidad\": " + Num(light.intensity) + ", \"alcance\": " + Num(light.range)
            + ", \"angulo\": " + Num(light.spotAngle) + ", \"sombras\": " + Str(light.shadows.ToString())
            + ", \"fuerza_sombra\": " + Num(light.shadowStrength) + ", \"rebote\": " + Num(light.bounceIntensity)
            + ", \"mascara\": " + light.cullingMask + ", \"modo\": " + Str(light.renderMode.ToString())
            + ", \"cookie\": " + (light.cookie != null ? "true" : "false") + ", \"grupo\": " + Str(group)
            + ", \"horneada\": " + (light.isBaked ? "true" : "false")
            + ", \"mundo\": " + Mat(light.transform.localToWorldMatrix) + "}");
    }

    private static string Ambient(Context ctx)
    {
        var sh = RenderSettings.ambientProbe;
        var coefficients = new List<string>();
        for (int c = 0; c < 3; c++) for (int i = 0; i < 9; i++) coefficients.Add(Num(sh[c, i]));
        var json = new StringBuilder("{");
        json.Append("\"modo\": ").Append(Str(RenderSettings.ambientMode.ToString()));
        json.Append(", \"color\": ").Append(Col(RenderSettings.ambientLight));
        json.Append(", \"intensidad\": ").Append(Num(RenderSettings.ambientIntensity));
        json.Append(", \"sh\": [").Append(String.Join(", ", coefficients.ToArray())).Append("]");
        json.Append(", \"reflejos\": {\"modo\": ").Append(Str(RenderSettings.defaultReflectionMode.ToString()))
            .Append(", \"intensidad\": ").Append(Num(RenderSettings.reflectionIntensity))
            .Append(", \"sondas\": ").Append(GameObject.FindObjectsOfType<ReflectionProbe>().Length)
            .Append(", \"cubo\": ").Append(ReflectionCube(ctx)).Append("}");
        LightProbes probes = LightmapSettings.lightProbes;
        json.Append(", \"sondas_luz\": ").Append(probes != null ? probes.count : 0);
        json.Append(", \"niebla\": ").Append(RenderSettings.fog ? "true" : "false");
        Material sky = RenderSettings.skybox;
        if (sky != null)
        {
            json.Append(", \"cielo\": {\"shader\": ").Append(Str(sky.shader.name));
            if (sky.HasProperty("_Tint")) json.Append(", \"tinte\": ").Append(Col(sky.GetColor("_Tint")));
            if (sky.HasProperty("_Exposure")) json.Append(", \"exposicion\": ").Append(Num(sky.GetFloat("_Exposure")));
            if (sky.HasProperty("_Rotation")) json.Append(", \"rotacion\": ").Append(Num(sky.GetFloat("_Rotation")));
            json.Append(", \"textura\": ").Append(sky.HasProperty("_Tex") && sky.GetTexture("_Tex") != null ? "true" : "false").Append("}");
        }
        return json.Append("}").ToString();
    }

    /// <summary>The default reflection, unity_SpecCube0 of every renderer outside reflection probes (the map's baked
    /// ReflectionProbe-0, or its skybox), as the Standard shader reads it: Unity_GlossyEnvironment samples mip
    /// r (1.7 - 0.7 r) * 6 along R. The cubemap is not readable, so Unity's own Hidden/CubeCopy draws each level
    /// (_Level) face by face, a quad whose texture coordinates are the directions, at that level's size:
    /// reflejo/mip<m>.exr holds the six faces +X -X +Y -Y +Z -Z side by side, each seen down its axis with
    /// LookRotation(axis, up), up +Y (-Z for +Y, +Z for -Y): the raw texels ("crudo"), to be decoded with "hdr",
    /// unity_SpecCube0_HDR, which also carries the reflection intensity (GammaToLinear(intensity) in a linear
    /// project, measured). Null without one (Unity's black cube: a map with no baked reflections).</summary>
    private static string ReflectionCube(Context ctx)
    {
        var cube = ReflectionProbe.defaultTexture as Cubemap;
        if (cube == null || cube.name == "UnityBlackCube") return "null";
        Shader shader = null;
        foreach (Shader candidate in Resources.FindObjectsOfTypeAll<Shader>())
            if (candidate.name == "Hidden/CubeCopy") { shader = candidate; break; }
        if (shader == null) { ctx.warnings.Add("reflection: the shader Hidden/CubeCopy is missing"); return "null"; }
        Directory.CreateDirectory(Path.Combine(ctx.folder, "reflejo"));
        var material = new Material(shader);
        var files = new List<string>();
        RenderTexture previous = RenderTexture.active;
        try
        {
            material.SetTexture("_MainTex", cube);
            Vector3[] forward = { Vector3.right, Vector3.left, Vector3.up, Vector3.down, Vector3.forward, Vector3.back };
            Vector3[] up = { Vector3.up, Vector3.up, Vector3.back, Vector3.forward, Vector3.up, Vector3.up };
            int levels = Math.Min(cube.mipmapCount, 7);   // Unity reads up to mip 6 (UNITY_SPECCUBE_LOD_STEPS)
            for (int level = 0; level < levels; level++)
            {
                int size = Math.Max(1, cube.width >> level);
                material.SetFloat("_Level", level);
                var target = RenderTexture.GetTemporary(size, size, 0, RenderTextureFormat.ARGBHalf, RenderTextureReadWrite.Linear);
                var strip = new Texture2D(6 * size, size, TextureFormat.RGBAHalf, false, true);
                try
                {
                    for (int face = 0; face < 6; face++)
                    {
                        Vector3 right = Vector3.Cross(up[face], forward[face]);
                        RenderTexture.active = target;
                        GL.PushMatrix();
                        GL.LoadOrtho();
                        material.SetPass(0);
                        GL.Begin(GL.QUADS);
                        for (int corner = 0; corner < 4; corner++)
                        {
                            float x = corner == 1 || corner == 2 ? 1f : 0f, y = corner >= 2 ? 1f : 0f;
                            Vector3 d = forward[face] + (2f * x - 1f) * right + (2f * y - 1f) * up[face];
                            GL.MultiTexCoord3(0, d.x, d.y, d.z);
                            GL.Vertex3(x, y, 0f);
                        }
                        GL.End();
                        GL.PopMatrix();
                        strip.ReadPixels(new Rect(0, 0, size, size), face * size, 0);
                    }
                    strip.Apply();
                    string file = "reflejo/mip" + level + ".exr";
                    File.WriteAllBytes(Path.Combine(ctx.folder, file), strip.EncodeToEXR(Texture2D.EXRFlags.None));
                    files.Add(Str(file));
                }
                finally
                {
                    RenderTexture.active = previous;
                    RenderTexture.ReleaseTemporary(target);
                    UnityEngine.Object.Destroy(strip);
                }
            }
        }
        catch (Exception e)
        {
            ctx.warnings.Add("reflection: " + e.Message);
            return "null";
        }
        finally
        {
            RenderTexture.active = previous;
            UnityEngine.Object.Destroy(material);
        }
        Vector4 hdr = ReflectionProbe.defaultTextureHDRDecodeValues;
        return "{\"textura\": " + Str(cube.name) + ", \"formato\": " + Str(cube.format.ToString()) + ", \"tamano\": "
            + cube.width + ", \"crudo\": true, \"archivos\": [" + String.Join(", ", files.ToArray()) + "], \"hdr\": ["
            + Num(hdr.x) + ", " + Num(hdr.y) + ", " + Num(hdr.z) + ", " + Num(hdr.w) + "]}";
    }

    // Studio's own shading settings, saved with each scene (System > ambient shadow, outline, ramp) and given
    // to every Koikatsu shader as globals: _ambientshadowG (its colour, alpha = 1 - depth), _LineColorG,
    // _linewidthG and the ramp texture _RampG, which turns N.L into the lit/shadow mix.
    private static string ShadingJson(Context ctx)
    {
        var json = new StringBuilder("{");
        foreach (string name in new[] { "_ambientshadowG", "_ambientshadow", "_LineColorG" })
        {
            Vector4 v = Shader.GetGlobalVector(name);
            json.Append(Str(name)).Append(": [").Append(Num(v.x)).Append(", ").Append(Num(v.y)).Append(", ")
                .Append(Num(v.z)).Append(", ").Append(Num(v.w)).Append("], ");
        }
        foreach (string name in new[] { "_linewidthG", "_FaceShadowG", "_FaceNormalG" })
            json.Append(Str(name)).Append(": ").Append(Num(Shader.GetGlobalFloat(name))).Append(", ");
        Vector4 st = Shader.GetGlobalVector("_RampG_ST");
        json.Append("\"_RampG_ST\": [").Append(Num(st.x)).Append(", ").Append(Num(st.y)).Append(", ")
            .Append(Num(st.z)).Append(", ").Append(Num(st.w)).Append("], ");
        Texture ramp = Shader.GetGlobalTexture("_RampG");
        json.Append("\"_RampG\": ").Append(ramp != null ? AddTexture(ctx, ramp, "data") : -1);
        SceneInfo info = Studio.Studio.Instance.sceneInfo;
        if (info != null)
            json.Append(", \"escena\": {\"ambientShadow\": ").Append(Col(info.ambientShadow))
                .Append(", \"ambientShadowG\": ").Append(Num(info.ambientShadowG))
                .Append(", \"lineColorG\": ").Append(Num(info.lineColorG))
                .Append(", \"lineWidthG\": ").Append(Num(info.lineWidthG))
                .Append(", \"rampG\": ").Append(info.rampG).Append("}");
        return json.Append("}").ToString();
    }

    private static string CameraJson(Context ctx)
    {
        Camera camera = ctx.camera;
        if (camera == null) return "null";
        var json = new StringBuilder("{");
        json.Append("\"fov\": ").Append(Num(camera.fieldOfView)).Append(", \"cerca\": ").Append(Num(camera.nearClipPlane));
        json.Append(", \"lejos\": ").Append(Num(camera.farClipPlane)).Append(", \"aspecto\": ").Append(Num(camera.aspect));
        json.Append(", \"ancho\": ").Append(Screen.width).Append(", \"alto\": ").Append(Screen.height);
        json.Append(", \"fondo\": ").Append(Col(camera.backgroundColor)).Append(", \"limpiar\": ").Append(Str(camera.clearFlags.ToString()));
        json.Append(", \"hdr\": ").Append(camera.allowHDR ? "true" : "false");
        json.Append(", \"particulas_suaves\": ").Append(QualitySettings.softParticles ? "true" : "false");
        json.Append(", \"mundo\": ").Append(Mat(camera.transform.localToWorldMatrix));
        var effects = new List<string>();
        var order = new List<string>();
        foreach (MonoBehaviour effect in camera.GetComponents<MonoBehaviour>())
        {
            if (effect == null || !effect.enabled) continue;
            string type = effect.GetType().Name;
            order.Add(Str(type));
            if (type == "BloomAndFlares")
                effects.Add("\"bloom\": {\"intensidad\": " + Num(Field<float>(effect, "bloomIntensity")) + ", \"umbral\": " + Num(Field<float>(effect, "bloomThreshold"))
                    + ", \"iteraciones\": " + Field<int>(effect, "bloomBlurIterations") + ", \"dispersion\": " + Num(Field<float>(effect, "sepBlurSpread"))
                    + ", \"mezcla\": " + Str(FieldText(effect, "screenBlendMode")) + "}");
            else if (type == "AmplifyColorEffect")
            {
                string lut = "null";
                Texture texture = Field<Texture>(effect, "LutTexture");
                if (texture != null)
                {
                    Texture2D copy = ReadTexture(texture, true);
                    File.WriteAllBytes(Path.Combine(ctx.folder, "lut.png"), copy.EncodeToPNG());
                    UnityEngine.Object.Destroy(copy);
                    lut = Str("lut.png");
                }
                string blendLut = "null";
                Texture blendTexture = Field<Texture>(effect, "LutBlendTexture");
                if (blendTexture != null)
                {
                    Texture2D copy = ReadTexture(blendTexture, true);
                    File.WriteAllBytes(Path.Combine(ctx.folder, "lut_mezcla.png"), copy.EncodeToPNG());
                    UnityEngine.Object.Destroy(copy);
                    blendLut = Str("lut_mezcla.png");
                }
                effects.Add("\"color\": {\"lut\": " + lut + ", \"exposicion\": " + Num(Field<float>(effect, "Exposure"))
                    + ", \"tonemapper\": " + Str(FieldText(effect, "Tonemapper")) + ", \"mezcla\": " + Num(Field<float>(effect, "BlendAmount")) + ", \"lut_mezcla\": " + blendLut + "}");
            }
        }
        foreach (MonoBehaviour effect in camera.GetComponents<MonoBehaviour>())
        {
            if (effect == null || !effect.enabled) continue;
            string type = effect.GetType().Name;
            if (type == "VignetteAndChromaticAberration") effects.Add("\"vineta\": " + PublicFields(effect));
            else if (type == "AmplifyOcclusionEffect") effects.Add("\"oclusion\": " + PublicFields(effect));
            else if (type == "DepthOfField")
            {
                Transform target = Field<Transform>(effect, "focalTransform");
                float distance = target != null ? camera.WorldToViewportPoint(target.position).z
                                                : Field<float>(effect, "focalLength");
                effects.Add("\"profundidad_campo\": " + PublicFields(effect));
                effects.Add("\"distancia_focal\": " + Num(distance));
            }
        }
        json.Append(", \"efectos\": {").Append(String.Join(", ", effects.ToArray())).Append("}");
        json.Append(", \"orden_efectos\": [").Append(String.Join(", ", order.ToArray())).Append("]");
        return json.Append("}").ToString();
    }

    /// <summary>A camera effect's public settings (numbers, flags, enums), as Unity's inspector shows them.</summary>
    private static string PublicFields(object target)
    {
        var parts = new List<string>();
        foreach (FieldInfo field in target.GetType().GetFields(BindingFlags.Public | BindingFlags.Instance))
        {
            object value = field.GetValue(target);
            if (value is float) parts.Add(Str(field.Name) + ": " + Num((float)value));
            else if (value is int) parts.Add(Str(field.Name) + ": " + ((int)value).ToString(Inv));
            else if (value is bool) parts.Add(Str(field.Name) + ": " + ((bool)value ? "true" : "false"));
            else if (value is Enum) parts.Add(Str(field.Name) + ": " + Str(value.ToString()));
            else if (value is Color) parts.Add(Str(field.Name) + ": " + Col((Color)value));
        }
        return "{" + String.Join(", ", parts.ToArray()) + "}";
    }

    /// <summary>The baked lightmap of a renderer: which of LightmapSettings.lightmaps, and the scale and offset
    /// from its second UV set (Unity: uv2 * xy + zw). Empty when it has none.</summary>
    private static string LightmapJson(Context ctx, Renderer renderer)
    {
        int index = renderer.lightmapIndex;
        LightmapData[] maps = LightmapSettings.lightmaps;
        if (index < 0 || index >= 0xFFFE || maps == null || index >= maps.Length) return "";
        Vector4 st = renderer.lightmapScaleOffset;
        ctx.lightmapsUsed.Add(index);
        return ", \"lightmap\": {\"indice\": " + index + ", \"escala_desplazamiento\": [" + Num(st.x) + ", " + Num(st.y)
            + ", " + Num(st.z) + ", " + Num(st.w) + "]}";
    }

    /// <summary>The lightmaps the exported objects use (null for the others), as textures the shader samples:
    /// the RGBM colour (decoded with unity_Lightmap_HDR: x * a^y * rgb) and, in directional mode, the dominant
    /// direction (xyz - 0.5) with its rebalancing factor in w.</summary>
    private static string LightmapsJson(Context ctx)
    {
        LightmapData[] maps = LightmapSettings.lightmaps;
        var list = new List<string>();
        for (int i = 0; maps != null && i < maps.Length; i++)
        {
            if (!ctx.lightmapsUsed.Contains(i)) { list.Add("null"); continue; }
            Texture2D color = maps[i].lightmapColor, direction = maps[i].lightmapDir;
            int c = color != null ? AddTexture(ctx, color, "color") : -1;
            int d = direction != null && LightmapSettings.lightmapsMode == LightmapsMode.CombinedDirectional
                ? AddTexture(ctx, direction, "data") : -1;
            list.Add("{\"color\": " + c + ", \"direccion\": " + d + "}");
        }
        Vector4 hdr = Shader.GetGlobalVector("unity_Lightmap_HDR");
        return "{\"modo\": " + Str(LightmapSettings.lightmapsMode.ToString()) + ", \"hdr\": [" + Num(hdr.x) + ", " + Num(hdr.y)
            + ", " + Num(hdr.z) + ", " + Num(hdr.w) + "], \"mapas\": [" + String.Join(", ", list.ToArray()) + "]}";
    }

    // Unity's Standard shader comes in two builds: the game's own (linear project: dielectric F0 0.04, the
    // diffuse is 0.96 of the albedo) and the copies some mod maps carry from gamma-space projects (F0 0.22,
    // 0.78 of the albedo, ambient light and lightmaps handled as gamma values). Only the compiled code tells
    // them apart, so each Standard-family shader is drawn once off-screen: a white quad under a white
    // directional light falling head-on, minus the same quad black, minus both with the light off, leaves
    // the share of the albedo that light gets (ambient and reflections cancel out).
    private static float StandardDiffuse(Context ctx, Shader shader)
    {
        float value;
        int key = shader.GetInstanceID();
        if (ctx.shaderProbe.TryGetValue(key, out value)) return value;
        value = -1f;
        const int layer = 31;
        GameObject quad = null, eye = null, lamp = null;
        Material material = null;
        RenderTexture target = null;
        Texture2D pixel = null;
        var silenced = new List<Light>();
        RenderTexture previous = RenderTexture.active;
        try
        {
            quad = GameObject.CreatePrimitive(PrimitiveType.Quad);
            UnityEngine.Object.DestroyImmediate(quad.GetComponent<Collider>());
            quad.layer = layer;
            quad.transform.position = new Vector3(0f, -5000f, 0f);
            material = new Material(shader);
            material.shaderKeywords = new string[0];
            if (material.HasProperty("_Metallic")) material.SetFloat("_Metallic", 0f);
            if (material.HasProperty("_Glossiness")) material.SetFloat("_Glossiness", 0f);
            if (material.HasProperty("_SpecColor")) material.SetColor("_SpecColor", Color.black);
            quad.GetComponent<Renderer>().sharedMaterial = material;
            eye = new GameObject("KKBP probe camera");
            Camera camera = eye.AddComponent<Camera>();
            camera.enabled = false;
            camera.transform.position = new Vector3(0f, -5000f, -1f);
            camera.orthographic = true;
            camera.orthographicSize = 0.25f;
            camera.nearClipPlane = 0.01f;
            camera.farClipPlane = 10f;
            camera.cullingMask = 1 << layer;
            camera.clearFlags = CameraClearFlags.SolidColor;
            camera.backgroundColor = Color.black;
            camera.renderingPath = RenderingPath.Forward;
            camera.allowHDR = true;
            target = RenderTexture.GetTemporary(4, 4, 24, RenderTextureFormat.ARGBFloat, RenderTextureReadWrite.Linear);
            camera.targetTexture = target;
            lamp = new GameObject("KKBP probe light");
            Light light = lamp.AddComponent<Light>();
            light.type = LightType.Directional;
            light.color = Color.white;
            light.intensity = 1f;
            light.shadows = LightShadows.None;
            light.cullingMask = 1 << layer;
            light.renderMode = LightRenderMode.ForcePixel;
            lamp.transform.rotation = Quaternion.identity;   // shines along +z, onto the quad's face
            foreach (Light other in UnityEngine.Object.FindObjectsOfType<Light>())
                if (other != light && other.enabled) { other.enabled = false; silenced.Add(other); }
            pixel = new Texture2D(4, 4, TextureFormat.RGBAFloat, false, true);
            var r = new float[4];
            int k = 0;
            foreach (bool on in new[] { true, false })
                foreach (Color albedo in new[] { Color.white, Color.black })
                {
                    light.enabled = on;
                    material.SetColor("_Color", albedo);
                    camera.Render();
                    RenderTexture.active = target;
                    pixel.ReadPixels(new Rect(0, 0, 4, 4), 0, 0);
                    pixel.Apply();
                    r[k++] = pixel.GetPixel(2, 2).r;
                }
            value = (r[0] - r[1]) - (r[2] - r[3]);
        }
        catch (Exception error)
        {
            ctx.warnings.Add("test of the shader " + shader.name + ": " + error.Message);
        }
        finally
        {
            foreach (Light other in silenced) if (other != null) other.enabled = true;
            RenderTexture.active = previous;
            if (target != null) RenderTexture.ReleaseTemporary(target);
            if (pixel != null) UnityEngine.Object.Destroy(pixel);
            if (quad != null) UnityEngine.Object.DestroyImmediate(quad);
            if (eye != null) UnityEngine.Object.DestroyImmediate(eye);
            if (lamp != null) UnityEngine.Object.DestroyImmediate(lamp);
            if (material != null) UnityEngine.Object.DestroyImmediate(material);
        }
        ctx.shaderProbe[key] = value;
        return value;
    }

    private static T Field<T>(object target, string name)
    {
        var field = target.GetType().GetField(name);
        if (field == null) return default(T);
        object value = field.GetValue(target);
        return value is T ? (T)value : default(T);
    }

    private static string FieldText(object target, string name)
    {
        var field = target.GetType().GetField(name);
        object value = field != null ? field.GetValue(target) : null;
        return value != null ? value.ToString() : "";
    }

    // ---------------------------------------------------------------- JSON helpers

    private static string Num(float value)
    {
        if (float.IsNaN(value) || float.IsInfinity(value)) return "0";
        return value.ToString("R", Inv);
    }

    private static string Col(Color c)
    {
        return "[" + Num(c.r) + ", " + Num(c.g) + ", " + Num(c.b) + ", " + Num(c.a) + "]";
    }

    // Row-major 4x4.
    private static string Mat(Matrix4x4 m)
    {
        var values = new List<string>();
        for (int r = 0; r < 4; r++) for (int c = 0; c < 4; c++) values.Add(Num(m[r, c]));
        return "[" + String.Join(", ", values.ToArray()) + "]";
    }

    private static string Str(string s)
    {
        if (s == null) return "null";
        var b = new StringBuilder("\"");
        foreach (char ch in s)
        {
            switch (ch)
            {
                case '"': b.Append("\\\""); break;
                case '\\': b.Append("\\\\"); break;
                case '\n': b.Append("\\n"); break;
                case '\r': b.Append("\\r"); break;
                case '\t': b.Append("\\t"); break;
                default:
                    if (ch < 0x20) b.Append("\\u").Append(((int)ch).ToString("x4"));
                    else b.Append(ch);
                    break;
            }
        }
        return b.Append('"').ToString();
    }

    private static string SafeName(string name)
    {
        var invalid = Path.GetInvalidFileNameChars();
        string safe = new string(name.Select(c => invalid.Contains(c) || c == ' ' ? '_' : c).ToArray());
        return safe.Length > 40 ? safe.Substring(0, 40) : (safe.Length == 0 ? "texture" : safe);
    }
}
