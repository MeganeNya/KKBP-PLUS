// EXPORT SCENE, Timeline part: what Timeline animates in the scenario, sampled at 30 frames per second
// from 0 to Timeline's duration (the frames of KKBridge's camera.vmd and _timeline.vmd, which also
// start at Timeline's 0 and run at 30 FPS).
//
// Every sampled time is a real game frame, read as the game draws it. Timeline's Seek (the same as
// dragging its cursor) only sets values: Studio and the plugins apply most of them later in that frame,
// in LateUpdate (item FK, KKPE's bones and blendshapes, the item's guide object, Dynamic Bone physics,
// the camera). So the capture seeks after Update and reads the scene at the end of the frame, after
// everything has moved. 1.5.0 read the scene right after Seek and got those parts a frame late or not
// at all: item shapes up to 18 cm off, physics missing.
//
// Physics depends on the frame rate (Dynamic Bone steps at 60 Hz and KK_Fix_DynamicBones drops the
// inertia on frames without a step). When the exported items have Dynamic Bone or Cloth, the game runs
// (Time.captureFramerate) at the multiple of 30 FPS closest to its own frame rate and keeps one frame
// in every few, so the physics moves as when the user plays Timeline. Before frame 0 it stays a second
// at time 0, as when the user waits before pressing play.
//
// Only what changes is written ("animacion" in escena.json, see Json). Deformed skinned meshes are
// written as whole vertex states into mallas.bin, once per different shape. Animator-driven items move
// as in the game too, since every frame is a real one. Particle systems keep the exported instant.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Reflection;
using System.Text;
using UnityEngine;

public static partial class KKBPSceneExport
{
    private const int AnimationFps = 30;
    private const int MaxFrames = 30 * 60 * 5;                    // five minutes
    private const int MaxSubsteps = 8;                            // 240 FPS for the physics
    private const int MaxGameFrames = 30000;                      // fewer physics substeps on long timelines
    private const long MaxDeformationBytes = 768L * 1024 * 1024;  // vertex states in mallas.bin

    /// <summary>An export in progress: message is the status line, summary is set at the end.</summary>
    public sealed class Job
    {
        public string message;
        public string summary;
        /// <summary>EXPORT ALL: plays the Timeline once for everything (game frames per sampled frame, frames, what
        /// samples one of them). Null: the scenery plays it on its own.</summary>
        public Func<int, int, Action<int>, IEnumerator> together;
        public Func<string> togetherError;
    }

    /// <summary>One sampled value per frame; the whole series is kept only once it differs from frame 0.</summary>
    private sealed class Track
    {
        private readonly int width;
        private readonly float[] one = new float[1];
        private float[] first;
        private List<float> all;
        private int frames;

        public Track(int width) { this.width = width; }

        public bool Changed { get { return all != null; } }

        public void Add(float[] value)
        {
            if (first == null)
            {
                first = (float[])value.Clone();
                frames = 1;
                return;
            }
            if (all == null)
            {
                bool same = true;
                for (int i = 0; i < width; i++)
                    if (Mathf.Abs(value[i] - first[i]) > 1e-5f) { same = false; break; }
                if (same) { frames++; return; }
                all = new List<float>(width * frames * 2);
                for (int f = 0; f < frames; f++) all.AddRange(first);
            }
            all.AddRange(value);
            frames++;
        }

        public void Add(float value)
        {
            one[0] = value;   // Add copies what it keeps: the buffer can be reused
            Add(one);
        }

        public string Json()
        {
            var b = new StringBuilder("[");
            for (int i = 0; i < all.Count; i++)
            {
                if (i > 0) b.Append(", ");
                float v = all[i];
                b.Append(float.IsNaN(v) || float.IsInfinity(v) ? "0" : v.ToString("G7", CultureInfo.InvariantCulture));
            }
            return b.Append("]").ToString();
        }
    }

    /// <summary>A scene renderer: whether it shows, where it is and, if skinned, its shape in every frame.
    /// Every candidate has one; objectIndex is its entry in "objetos" once it is exported.</summary>
    private sealed class Tracked
    {
        public readonly Renderer renderer;
        public readonly bool skinned;
        public int objectIndex = -1;
        public bool added;            // AddRenderer has run for it (exported, or skipped as unexportable)
        public bool shown;            // visible in some captured frame
        public int vertices;
        public readonly Track world = new Track(16);
        public readonly Track visible = new Track(1);
        public float[] lastWorld;
        // skinned meshes: the vertex states written to mallas.bin and which one each frame shows
        public Mesh bake;
        public Mesh firstShown;       // hidden at the exported instant: its shape when Timeline first shows it
        public Vector3[] last;
        public readonly List<long> states = new List<long>();
        public readonly List<int> stateOfFrame = new List<int>();

        public Tracked(Renderer renderer)
        {
            this.renderer = renderer;
            var skin = renderer as SkinnedMeshRenderer;
            skinned = skin != null;
            vertices = skin != null && skin.sharedMesh != null ? skin.sharedMesh.vertexCount : 0;
        }

        public bool Deforms { get { return states.Count > 1; } }
        public bool Animated { get { return world.Changed || visible.Changed || Deforms; } }

        public void Release()
        {
            if (bake != null) UnityEngine.Object.Destroy(bake);
            if (firstShown != null) UnityEngine.Object.Destroy(firstShown);
            bake = firstShown = null;
        }
    }

    /// <summary>The animated properties of one material.</summary>
    private sealed class MaterialTracks
    {
        public readonly Material material;
        public readonly Dictionary<string, Track> colors = new Dictionary<string, Track>();
        public readonly Dictionary<string, Track> values = new Dictionary<string, Track>();

        public MaterialTracks(Material material)
        {
            this.material = material;
            foreach (string name in Properties.Names(material, 0)) colors[name] = new Track(4);
            foreach (string name in Properties.Names(material, 1)) values[name] = new Track(1);
        }
    }

    /// <summary>Timeline (Timeline.Timeline, by reflection: the plugin is optional).</summary>
    private sealed class TimelineControl
    {
        private const BindingFlags Any = BindingFlags.Static | BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
        private static readonly string[] LightFields = { "mundo", "color", "intensidad", "activa", "alcance", "angulo" };
        private object self;
        private MethodInfo seek, play, pause;
        private PropertyInfo time, playing, duration;
        private float length;

        // the game frames per sampled frame (physics) and what was sampled
        public int substeps = 1;
        private readonly List<MaterialTracks> materials = new List<MaterialTracks>();
        private readonly List<Dictionary<string, Track>> lights = new List<Dictionary<string, Track>>();
        private readonly Track cameraWorld = new Track(16);
        private readonly Track cameraFov = new Track(1);
        private readonly float[] matrix = new float[16];
        private readonly float[] color = new float[4];
        private long deformationBytes;
        private bool deformationFull;

        /// <summary>Null when Timeline is missing, empty or has no duration.</summary>
        public static TimelineControl Find()
        {
            Type type = null;
            foreach (Assembly assembly in AppDomain.CurrentDomain.GetAssemblies())
            {
                try { type = assembly.GetType("Timeline.Timeline", false); }
                catch (Exception) { type = null; }
                if (type != null) break;
            }
            if (type == null) return null;
            var control = new TimelineControl();
            FieldInfo selfField = type.GetField("_self", Any);
            control.self = selfField != null ? selfField.GetValue(null) : null;
            control.seek = type.GetMethod("Seek", Any, null, new[] { typeof(float) }, null);
            control.play = type.GetMethod("Play", Any, null, Type.EmptyTypes, null);
            control.pause = type.GetMethod("Pause", Any, null, Type.EmptyTypes, null);
            control.time = type.GetProperty("playbackTime", Any);
            control.playing = type.GetProperty("isPlaying", Any);
            control.duration = type.GetProperty("duration", Any);
            if (control.self == null || control.seek == null || control.time == null || control.duration == null) return null;
            FieldInfo list = type.GetField("_interpolables", Any);
            var interpolables = list != null ? list.GetValue(control.self) as ICollection : null;
            if (interpolables == null || interpolables.Count == 0) return null;
            control.length = control.Get<float>(control.duration);
            if (!(control.length > 0f)) return null;
            return control;
        }

        private T Get<T>(PropertyInfo property)
        {
            MethodInfo getter = property.GetGetMethod(true);
            return (T)getter.Invoke(getter.IsStatic ? null : self, null);
        }

        private void Call(MethodInfo method, params object[] arguments)
        {
            if (method != null) method.Invoke(method.IsStatic ? null : self, arguments);
        }

        public int Frames { get { return Math.Min(Mathf.FloorToInt(length * AnimationFps + 0.5f) + 1, MaxFrames); } }

        private void SeekTime(float t)
        {
            Call(seek, Mathf.Clamp(t, 0f, length));
        }

        /// <summary>Game frames per sampled frame: the game's own frame rate when the exported items have
        /// physics (Dynamic Bone, Cloth), else 1.</summary>
        public void ChooseSubsteps(List<Candidate> candidates, float gameFps)
        {
            substeps = 1;
            var roots = new HashSet<Transform>();
            foreach (Candidate c in candidates) if (c.root != null) roots.Add(c.root);
            bool physics = roots.Any(root => root.GetComponentsInChildren<Cloth>(true).Length > 0
                || root.GetComponentsInChildren<MonoBehaviour>(true).Any(b => b != null && b.GetType().Name.StartsWith("DynamicBone", StringComparison.Ordinal)));
            if (!physics || !(gameFps > 0f)) return;
            substeps = Mathf.Clamp(Mathf.RoundToInt(gameFps / AnimationFps), 1, MaxSubsteps);
            while (substeps > 1 && (long)(Frames - 1) * substeps > MaxGameFrames) substeps--;
        }

        /// <summary>Plays Timeline from 0 to its end, one real game frame per step, and samples every tracked
        /// renderer, material, light and the camera at the end of each kept frame. Puts Timeline, the frame
        /// rate and the camera controls back as they were.</summary>
        public IEnumerator Capture(Context ctx, Job job)
        {
            var seen = new HashSet<int>();
            foreach (Tracked t in ctx.tracked)
            {
                if (t.renderer == null) continue;
                foreach (Material material in t.renderer.sharedMaterials)
                    if (material != null && seen.Add(material.GetInstanceID())) materials.Add(new MaterialTracks(material));
            }
            foreach (Light light in ctx.lightObjects)
                lights.Add(LightFields.ToDictionary(f => f, f => new Track(f == "mundo" ? 16 : f == "color" ? 4 : 1)));

            int frames = Frames;
            int rate = AnimationFps * substeps;
            int lastStep = (frames - 1) * substeps;
            int preroll = substeps > 1 ? rate : 2;   // physics: a second at rest at time 0
            float oldTime = Get<float>(time);
            bool wasPlaying = playing != null && Get<bool>(playing);
            int oldRate = Time.captureFramerate;
            Studio.CameraControl cameraCtrl = Studio.Studio.Instance != null ? Studio.Studio.Instance.cameraCtrl : null;
            Studio.CameraControl.NoCtrlFunc noCtrl = null, noZoom = null, noKeys = null;
            var end = new WaitForEndOfFrame();
            try
            {
                if (wasPlaying) Call(pause);
                if (cameraCtrl != null)
                {
                    // the user's mouse and keys would move the camera into the animation
                    noCtrl = cameraCtrl.noCtrlCondition; noZoom = cameraCtrl.zoomCondition; noKeys = cameraCtrl.keyCondition;
                    cameraCtrl.noCtrlCondition = cameraCtrl.zoomCondition = cameraCtrl.keyCondition = () => true;
                }
                if (job.together != null)
                {
                    IEnumerator pass = job.together(substeps, frames, frame => Sample(ctx, frame));
                    while (pass.MoveNext()) yield return pass.Current;
                    if (job.togetherError() != null) throw new InvalidOperationException(job.togetherError());
                    lastStep = -preroll - 1;   // already sampled
                }
                Time.captureFramerate = rate;
                for (int step = -preroll; step <= lastStep; step++)
                {
                    yield return null;   // the next frame, after every Update and before LateUpdate
                    SeekTime(Math.Max(step, 0) / (float)rate);
                    yield return end;    // after LateUpdate and the render: the frame as the game shows it
                    if (step < 0 || step % substeps != 0) continue;
                    int frame = step / substeps;
                    Sample(ctx, frame);
                    if (frame % 10 == 0 || frame == frames - 1)
                        job.message = "Exporting the Timeline animation: " + (frames > 1 ? 100 * frame / (frames - 1) : 100)
                            + " % (frame " + (frame + 1) + " of " + frames
                            + (substeps > 1 ? ", physics at " + rate + " FPS" : "") + "). Do not touch the scene.";
                }
            }
            finally
            {
                Time.captureFramerate = oldRate;
                if (cameraCtrl != null)
                {
                    cameraCtrl.noCtrlCondition = noCtrl; cameraCtrl.zoomCondition = noZoom; cameraCtrl.keyCondition = noKeys;
                }
                SeekTime(oldTime);
                if (wasPlaying) Call(play);
                foreach (Tracked t in ctx.tracked)
                    if (t.bake != null) { UnityEngine.Object.Destroy(t.bake); t.bake = null; }
            }
            // Studio puts the exported instant back in this frame; the objects added after the capture
            // (hidden now, shown in some frame) are read from it
            yield return null;
            yield return end;
        }

        private void Sample(Context ctx, int frame)
        {
            foreach (Tracked t in ctx.tracked)
            {
                Renderer renderer = t.renderer;
                bool shows = Visible(renderer);
                t.visible.Add(shows ? 1f : 0f);
                if (shows) t.shown = true;
                if (renderer != null)
                {
                    if (t.lastWorld == null) t.lastWorld = new float[16];
                    Fill(t.lastWorld, WorldOf(renderer));
                }
                t.world.Add(t.lastWorld ?? matrix);   // destroyed: where it was last
                if (t.skinned) SampleShape(ctx, t, shows, frame);
            }
            foreach (MaterialTracks m in materials)
            {
                if (m.material == null) continue;
                foreach (KeyValuePair<string, Track> pair in m.colors)
                {
                    Color c = m.material.GetColor(pair.Key);
                    color[0] = c.r; color[1] = c.g; color[2] = c.b; color[3] = c.a;
                    pair.Value.Add(color);
                }
                foreach (KeyValuePair<string, Track> pair in m.values)
                    pair.Value.Add(m.material.GetFloat(pair.Key));
            }
            for (int i = 0; i < ctx.lightObjects.Count; i++)
            {
                Light light = ctx.lightObjects[i];
                Dictionary<string, Track> tracks = lights[i];
                if (light == null) continue;
                Fill(matrix, light.transform.localToWorldMatrix);
                tracks["mundo"].Add(matrix);
                color[0] = light.color.r; color[1] = light.color.g; color[2] = light.color.b; color[3] = light.color.a;
                tracks["color"].Add(color);
                tracks["intensidad"].Add(light.intensity);
                tracks["activa"].Add(light.enabled && light.gameObject.activeInHierarchy ? 1f : 0f);
                tracks["alcance"].Add(light.range);
                tracks["angulo"].Add(light.spotAngle);
            }
            if (ctx.camera != null)
            {
                Fill(matrix, ctx.camera.transform.localToWorldMatrix);
                cameraWorld.Add(matrix);
                cameraFov.Add(ctx.camera.fieldOfView);
            }
        }

        /// <summary>A skinned mesh's shape, baked only while it shows (hidden, its shape is not seen).</summary>
        private void SampleShape(Context ctx, Tracked t, bool shows, int frame)
        {
            int previous = Math.Max(t.states.Count - 1, 0);
            var renderer = t.renderer as SkinnedMeshRenderer;
            if (!shows || renderer == null || deformationFull || t.vertices == 0) { t.stateOfFrame.Add(previous); return; }
            if (t.bake == null) t.bake = new Mesh();
            renderer.BakeMesh(t.bake);
            Vector3[] now = t.bake.vertices;
            if (now.Length != t.vertices) { t.stateOfFrame.Add(previous); return; }
            if (t.objectIndex < 0 && t.firstShown == null) t.firstShown = UnityEngine.Object.Instantiate(t.bake);
            if (t.last == null) t.last = now;   // written only once the shape changes
            else if (Differs(t.last, now))
            {
                long bytes = (long)now.Length * 12 * (t.states.Count == 0 ? 2 : 1);
                if (deformationBytes + bytes > MaxDeformationBytes)
                {
                    deformationFull = true;
                    ctx.warnings.Add("deformations: more than " + (MaxDeformationBytes >> 20) + " MB, cut at frame " + frame);
                    t.stateOfFrame.Add(previous);
                    return;
                }
                if (t.states.Count == 0) t.states.Add(WriteVectors(ctx, t.last));
                t.states.Add(WriteVectors(ctx, now));
                deformationBytes += bytes;
                t.last = now;
            }
            t.stateOfFrame.Add(Math.Max(t.states.Count - 1, 0));
        }

        /// <summary>The "animacion" JSON: only the exported objects and materials, only what changed.</summary>
        public string Json(Context ctx)
        {
            var json = new StringBuilder("{");
            json.Append("\"fps\": ").Append(AnimationFps).Append(", \"fotogramas\": ").Append(Frames)
                .Append(", \"duracion\": ").Append(Num(length))
                .Append(", \"captura\": \"fotogramas del juego\", \"fps_juego\": ").Append(AnimationFps * substeps);
            var objects = new List<string>();
            foreach (Tracked t in ctx.tracked.Where(t => t.objectIndex >= 0 && t.Animated).OrderBy(t => t.objectIndex))
            {
                var parts = new List<string> { "\"objeto\": " + t.objectIndex };
                if (t.world.Changed) parts.Add("\"mundo\": " + t.world.Json());
                if (t.visible.Changed) parts.Add("\"visible\": " + t.visible.Json());
                if (t.Deforms)
                    parts.Add("\"deformacion\": {\"vertices\": " + t.vertices
                        + ", \"estados\": [" + String.Join(", ", t.states.Select(o => o.ToString(CultureInfo.InvariantCulture)).ToArray())
                        + "], \"fotogramas\": [" + String.Join(", ", t.stateOfFrame.Select(s => s.ToString(CultureInfo.InvariantCulture)).ToArray()) + "]}");
                objects.Add("{" + String.Join(", ", parts.ToArray()) + "}");
            }
            json.Append(",\n \"objetos\": [").Append(String.Join(",\n  ", objects.ToArray())).Append("]");
            var entries = new SortedDictionary<int, string>();
            foreach (MaterialTracks m in materials)
            {
                int index;
                if (m.material == null || !ctx.materials.TryGetValue(m.material.GetInstanceID(), out index)) continue;
                var colors = m.colors.Where(p => p.Value.Changed).Select(p => Str(p.Key) + ": " + p.Value.Json()).ToArray();
                var values = m.values.Where(p => p.Value.Changed).Select(p => Str(p.Key) + ": " + p.Value.Json()).ToArray();
                if (colors.Length == 0 && values.Length == 0) continue;
                entries[index] = "{\"material\": " + index + ", \"colores\": {" + String.Join(", ", colors) + "}, \"valores\": {" + String.Join(", ", values) + "}}";
            }
            json.Append(",\n \"materiales\": [").Append(String.Join(",\n  ", entries.Values.ToArray())).Append("]");
            var lightJson = new List<string>();
            for (int i = 0; i < lights.Count; i++)
            {
                var changed = LightFields.Where(f => lights[i][f].Changed).Select(f => Str(f) + ": " + lights[i][f].Json()).ToArray();
                if (changed.Length > 0) lightJson.Add("{\"luz\": " + i + ", " + String.Join(", ", changed) + "}");
            }
            json.Append(",\n \"luces\": [").Append(String.Join(",\n  ", lightJson.ToArray())).Append("]");
            var camera = new List<string>();
            if (cameraWorld.Changed) camera.Add("\"mundo\": " + cameraWorld.Json());
            if (cameraFov.Changed) camera.Add("\"fov\": " + cameraFov.Json());
            json.Append(",\n \"camara\": {").Append(String.Join(", ", camera.ToArray())).Append("}");
            return json.Append("}").ToString();
        }
    }

    private static void Fill(float[] values, Matrix4x4 m)
    {
        for (int r = 0; r < 4; r++) for (int c = 0; c < 4; c++) values[r * 4 + c] = m[r, c];
    }

    private static bool Differs(Vector3[] a, Vector3[] b)
    {
        for (int i = 0; i < a.Length; i++)
        {
            Vector3 d = a[i] - b[i];
            if (Mathf.Abs(d.x) > 1e-5f || Mathf.Abs(d.y) > 1e-5f || Mathf.Abs(d.z) > 1e-5f) return true;
        }
        return false;
    }
}
