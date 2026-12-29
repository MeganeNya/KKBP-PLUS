using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text;
using KKBridge.Vmd;
using Studio;
using UnityEngine;

namespace KKBridgeFix
{
    // Companion capture preserves data VMD cannot describe. No source scene changes.
    public static class ExactFaceCapture
    {
        private static readonly BepInEx.Logging.ManualLogSource CaptureLog = BepInEx.Logging.Logger.CreateLogSource("KKBridge Capture");
        private sealed class MaterialEntry { public Renderer renderer; public int slot; public string role; }
        private sealed class Capture
        {
            public int id; public Transform root; public OCIChar character;
            public Transform bodyRoot, bodyCenter;
            public readonly SortedDictionary<string,Transform> bodyAnchors = new SortedDictionary<string,Transform>(StringComparer.Ordinal);
            public readonly List<Transform> bones = new List<Transform>();
            public readonly List<SkinnedMeshRenderer> meshes = new List<SkinnedMeshRenderer>();
            public readonly List<MaterialEntry> materials = new List<MaterialEntry>();
            public readonly List<string> samples = new List<string>();
            public float firstTime; public uint lastFrame; public string metadata;
        }
        private static readonly Dictionary<OCIChar,Capture> ByCharacter = new Dictionary<OCIChar,Capture>();
        private static readonly Dictionary<int,Capture> ById = new Dictionary<int,Capture>();
        private static readonly System.Random IdRandom = new System.Random();
        private static readonly string[] TextureProperties = {"_MainTex", "_overtex1", "_overtex2", "_overtex3"};
        private static readonly string[] FloatProperties = {"_rotation", "_alpha", "_alpha_a", "_alpha_b", "_liquidface", "_SpecularPower", "_SpecularPowerNail"};
        private static readonly string[] ColorProperties = {"_Color", "_Color2", "_Color3", "_overcolor1", "_overcolor2", "_overcolor3"};
        private static readonly string[] StatusProperties = {"eyebrowPtn", "eyebrowOpenMax", "eyesPtn", "eyesOpenMax", "eyesBlink", "eyesYure", "mouthPtn", "mouthOpenMax", "mouthFixed", "tongueState", "hohoAkaRate", "tearsLv", "hideEyesHighlight"};
        private static MethodInfo PlaybackGetter;
        private static Type TimelineType;
        private static bool TimingActive, PreviousPlaying;
        private static float PreviousTime, PreviousTimeScale, ExportDuration;
        private static uint NextFrame;

        private static Type TimelineApi()
        { if(TimelineType==null) TimelineType=Type.GetType("Timeline.Timeline,Timeline"); if(TimelineType==null)throw new InvalidOperationException("Timeline API unavailable"); return TimelineType; }
        private static object TimelineProperty(string name)
        { return TimelineApi().GetProperty(name,BindingFlags.Public|BindingFlags.Static).GetValue(null,null); }
        private static void TimelineCall(string name, params object[] args)
        { TimelineApi().GetMethod(name,BindingFlags.Public|BindingFlags.Static).Invoke(null,args); }
        public static void Begin()
        {
            if(TimingActive) End();
            PreviousTime=Convert.ToSingle(TimelineProperty("playbackTime"),CultureInfo.InvariantCulture);
            PreviousPlaying=Convert.ToBoolean(TimelineProperty("isPlaying"),CultureInfo.InvariantCulture);
            ExportDuration=Convert.ToSingle(TimelineProperty("duration"),CultureInfo.InvariantCulture);
            PreviousTimeScale=Time.timeScale;NextFrame=0;
            TimelineCapturePhases.Begin();
            TimingActive=true;
            ByCharacter.Clear();ById.Clear();
            TimelineCall("Stop");Time.timeScale=1f;
        }
        public static void PrepareFrame()
        {
            if(!TimingActive)throw new InvalidOperationException("Facial export timing session was not initialized");
            TimelineCall("Pause");
            float time=Math.Min(NextFrame/30f,ExportDuration);
            TimelineCall("Seek",time); Time.timeScale=1f;
            float actual=Convert.ToSingle(TimelineProperty("playbackTime"),CultureInfo.InvariantCulture);
            if(Single.IsNaN(actual)||Single.IsInfinity(actual)||Math.Abs(actual-time)>0.00001f)
                throw new InvalidOperationException("Timeline did not seek to the required export sample time");
            NextFrame++;
        }
        public static void End()
        {
            if(!TimingActive)return;
            TimingActive=false;
            TimelineCapturePhases.End();
            try { TimelineCall("Pause");TimelineCall("Seek",PreviousTime);if(PreviousPlaying)TimelineCall("Play"); }
            finally {Time.timeScale=PreviousTimeScale;}
        }

        public static bool IsFacialBone(string name)
        {
            if (String.IsNullOrEmpty(name)) return false;
            string lower = name.ToLowerInvariant();
            if (!(lower.StartsWith("cf_") || lower.StartsWith("cm_"))) return false;
            foreach (string part in new string[]{"face", "mouth", "eye", "mayu", "nose", "chin", "cheek", "ear", "hitomi", "tang"})
                if (lower.IndexOf(part, StringComparison.Ordinal) >= 0) return true;
            return false;
        }
        private static string PathOf(Transform item, Transform root)
        {
            if (item == null) return "";
            List<string> parts = new List<string>();
            while (item != null && item != root) { parts.Add(item.name); item=item.parent; }
            parts.Reverse(); return String.Join("/", parts.ToArray());
        }
        private static void AddRenderer(Capture c, Renderer renderer, string role)
        {
            if (renderer == null) return;
            foreach (MaterialEntry old in c.materials) if (old.renderer == renderer) return;
            SkinnedMeshRenderer skinned = renderer as SkinnedMeshRenderer;
            if (skinned != null && skinned.sharedMesh != null && !c.meshes.Contains(skinned)) c.meshes.Add(skinned);
            Material[] materials=renderer.sharedMaterials;
            for (int slot=0; slot<materials.Length; slot++) if (materials[slot] != null) c.materials.Add(new MaterialEntry{renderer=renderer,slot=slot,role=role});
        }
        private static void AddRenderers(Capture c, Renderer[] renderers, string role)
        { if (renderers != null) foreach (Renderer renderer in renderers) AddRenderer(c,renderer,role); }
        private static void AddBoneTree(Capture c, Transform head)
        {
            if (head == null) return;
            if (IsFacialBone(head.name) && !c.bones.Contains(head)) c.bones.Add(head);
            foreach (Transform bone in head.GetComponentsInChildren<Transform>(true))
            {
                if (!IsFacialBone(bone.name)) continue;
                Transform parent=bone;
                while (parent != null && parent != head && parent != c.root)
                { if (!c.bones.Contains(parent)) c.bones.Add(parent); parent=parent.parent; }
            }
        }
        private static Capture Create(OCIChar character)
        {
            Capture c=new Capture(); c.character=character; c.root=character.charInfo.transform;
            Transform[] descendants=c.root.GetComponentsInChildren<Transform>(true);
            // Koikatsu keeps control/reference skeletons alongside the skinned
            // skeleton. Reuse the VMD exporter's canonical selection verbatim.
            Dictionary<string,Transform> first=new Dictionary<string,Transform>();
            foreach(BoneMapEntry entry in BoneMapper.GetAllEntries())
            {
                foreach(Transform bone in descendants)
                    if(bone != null && bone.name==entry.KkName){first[entry.KkName]=bone;break;}
            }
            Dictionary<string,Transform> selected=BoneSelection.Select(c.root,first);
            if(System.Object.ReferenceEquals(selected,first))
            {
                // Without a skin hierarchy, names must genuinely be unique.
                selected=new Dictionary<string,Transform>();
                foreach(BoneMapEntry entry in BoneMapper.GetAllEntries())
                {
                    Transform bone=UniqueBodyBone(descendants,entry.KkName,entry.KkName=="cf_n_height"||entry.KkName=="cf_j_hips");
                    if(bone != null)selected[entry.KkName]=bone;
                }
            }
            if(!selected.TryGetValue("cf_n_height",out c.bodyRoot) || c.bodyRoot==null)
                throw new InvalidOperationException("KKBridge body capture: missing source bone cf_n_height in the selected skin hierarchy.");
            if(!selected.TryGetValue("cf_j_hips",out c.bodyCenter) || c.bodyCenter==null)
                throw new InvalidOperationException("KKBridge body capture: missing source bone cf_j_hips in the selected skin hierarchy.");
            if(!Within(c.bodyCenter,c.bodyRoot))
                throw new InvalidOperationException("KKBridge body capture: selected root and hips belong to different hierarchies.");
            foreach(BoneMapEntry entry in BoneMapper.GetAllEntries())
            {
                Transform bone;
                if(selected.TryGetValue(entry.KkName,out bone) && Within(bone,c.bodyRoot) && !c.bodyAnchors.ContainsKey(entry.MmdName))c.bodyAnchors.Add(entry.MmdName,bone);
            }
            CaptureLog.LogInfo("Body capture: "+PathOf(c.bodyRoot,c.root)+" / "+PathOf(c.bodyCenter,c.root));
            do { c.id=IdRandom.Next(1, 16000000); } while(ById.ContainsKey(c.id));
            ChaControl info=character.charInfo;
            if (info.objHeadBone != null) AddBoneTree(c,info.objHeadBone.transform);
            if (info.objTongueEx != null) AddBoneTree(c,info.objTongueEx.transform);
            AddRenderer(c, info.rendFace, "face");
            AddRenderers(c, info.rendEye, "iris"); AddRenderers(c, info.rendEyeW, "eyeWhite");
            AddRenderer(c, info.rendEyelineUp, "eyeline"); AddRenderer(c, info.rendEyelineDown, "eyeline"); AddRenderer(c, info.rendEyebrow, "eyebrow");
            if (info.fbsCtrl != null)
            {
                foreach (FBSBase control in new FBSBase[]{info.fbsCtrl.EyesCtrl,info.fbsCtrl.MouthCtrl,info.fbsCtrl.EyebrowCtrl})
                    if(control != null && control.FBSTarget != null) foreach(FBSTargetInfo target in control.FBSTarget)
                        if(target != null) AddRenderer(c,target.GetSkinnedMeshRenderer(),"faceController");
            }
            if(info.objHead != null) foreach(Renderer renderer in info.objHead.GetComponentsInChildren<Renderer>(true)) AddRenderer(c,renderer,"headAuxiliary");
            if(info.objTongueEx != null) foreach(Renderer renderer in info.objTongueEx.GetComponentsInChildren<Renderer>(true)) AddRenderer(c,renderer,"tongue");
            c.bones.Sort(delegate(Transform a, Transform b){return String.CompareOrdinal(PathOf(a,c.root),PathOf(b,c.root));});
            c.metadata=Metadata(c); ById.Add(c.id,c); return c;
        }
        private static float PlaybackTime(uint frame)
        {
            try
            {
                if(PlaybackGetter == null)
                { Type timeline=Type.GetType("Timeline.Timeline,Timeline"); if(timeline != null) PlaybackGetter=timeline.GetProperty("playbackTime",BindingFlags.Public|BindingFlags.Static).GetGetMethod(); }
                if(PlaybackGetter != null) return Convert.ToSingle(PlaybackGetter.Invoke(null,null),CultureInfo.InvariantCulture);
            }
            catch(Exception) { }
            return frame/30f;
        }
        public static void Append(List<VmdMorphFrame> frames, OCIChar character, uint frame)
        {
            try { AppendCore(frames,character,frame); }
            catch(Exception error)
            {
                CaptureLog.LogError("Body export cancelled at frame "+frame+": "+error);
                throw;
            }
        }
        private static void AppendCore(List<VmdMorphFrame> frames, OCIChar character, uint frame)
        {
            if(frames == null || character == null || character.charInfo == null) return;
            Capture c;
            if(!ByCharacter.TryGetValue(character,out c) || frame <= c.lastFrame)
            {
                if(c != null) ById.Remove(c.id);
                c=Create(character); ByCharacter[character]=c;
            }
            float time=PlaybackTime(frame); if(c.samples.Count==0) c.firstTime=time;
            c.samples.Add(Sample(c,frame,time)); c.lastFrame=frame;
            frames.Add(new VmdMorphFrame{MorphName="KKCHARID",FrameNumber=frame,Weight=c.id});
            // VMD's optimizer collapses constant channels to frame zero. Keep
            // clip length even when only an iris material or facial bone moves.
            frames.Add(new VmdMorphFrame{MorphName="KKDURATION",FrameNumber=frame,Weight=frame+1f});
        }
        public static void Flush(ICollection<VmdMorphFrame> frames, string filePath)
        {
            if(frames == null || String.IsNullOrEmpty(filePath)) return;
            Capture c=null;
            foreach(VmdMorphFrame frame in frames) if(frame.MorphName=="KKCHARID")
            { if(!ById.TryGetValue((int)Math.Round(frame.Weight),out c)) return; break; }
            if(c == null || c.samples.Count==0) return;
            string json="{\"format\":\"KKBridgeFace\",\"version\":2,\"characterId\":"+c.id+",\"fps\":30,\"firstPlaybackTime\":"+N(c.firstTime)+",\"timingMode\":\"deterministicTimeline30fps\",\"sourceCoordinates\":\"Unity left handed Y up; quaternion XYZW\",\"boneTransformSpace\":\"absolute local relative to named source parent\",\"firstSampleIsRest\":false,"+c.metadata+",\"samples\":["+String.Join(",",c.samples.ToArray())+"]}";
            string target=System.IO.Path.ChangeExtension(filePath,".kkface.json");
            File.WriteAllText(target,json,new UTF8Encoding(false));
        }
        private static string Metadata(Capture c)
        {
            StringBuilder s=new StringBuilder("\"bodyCapture\":{\"version\":1,\"source\":\"preMmdPivot\",\"coordinates\":\"Unity left handed Y up; metres; quaternion XYZW\",\"rootBone\":\"cf_n_height\",\"centerBone\":\"cf_j_hips\",\"centerPositionSpace\":\"inverse root world rotation; root scale retained\",\"referencePositionMeaning\":\"MMD exporter rest reference; not first-frame neutral\"},\"bones\":["); bool sep=false;
            foreach(Transform bone in c.bones)
            {
                if(sep)s.Append(',');sep=true;
                s.Append("{\"name\":").Append(Q(bone.name)).Append(",\"path\":").Append(Q(PathOf(bone,c.root))).Append(",\"parent\":").Append(Q(bone.parent==null?"":bone.parent.name)).Append(",\"parentPath\":").Append(Q(PathOf(bone.parent,c.root))).Append('}');
            }
            s.Append("],\"meshes\":[");sep=false;
            foreach(SkinnedMeshRenderer renderer in c.meshes)
            {
                if(sep)s.Append(',');sep=true;
                s.Append("{\"name\":").Append(Q(renderer.name)).Append(",\"path\":").Append(Q(PathOf(renderer.transform,c.root))).Append(",\"shapes\":[");
                Mesh mesh=renderer.sharedMesh;
                for(int i=0;i<mesh.blendShapeCount;i++){if(i>0)s.Append(',');s.Append(Q(mesh.GetBlendShapeName(i)));}
                s.Append("],\"bindposes\":[");
                Matrix4x4[] binds=mesh.bindposes; Transform[] bones=renderer.bones;
                for(int i=0;i<binds.Length && i<bones.Length;i++)
                {
                    if(i>0)s.Append(',');
                    s.Append("{\"bone\":").Append(Q(bones[i]==null?"":bones[i].name)).Append(",\"path\":").Append(Q(PathOf(bones[i],c.root))).Append(",\"boneToRenderer\":");
                    Matrix4x4 matrix=binds[i].inverse; s.Append('[');
                    for(int row=0;row<4;row++)for(int col=0;col<4;col++){if(row!=0||col!=0)s.Append(',');s.Append(N(matrix[row,col]));}
                    s.Append("]}");
                }
                s.Append("]}");
            }
            s.Append("],\"materials\":[");sep=false;
            foreach(MaterialEntry entry in c.materials)
            {
                if(sep)s.Append(',');sep=true;
                s.Append("{\"renderer\":").Append(Q(entry.renderer.name)).Append(",\"path\":").Append(Q(PathOf(entry.renderer.transform,c.root))).Append(",\"slot\":").Append(entry.slot).Append(",\"role\":").Append(Q(entry.role)).Append(",\"name\":").Append(Q(entry.renderer.sharedMaterials[entry.slot].name)).Append('}');
            }
            return s.Append(']').ToString();
        }
        private static string Sample(Capture c,uint frame,float time)
        {
            StringBuilder s=new StringBuilder("{\"frame\":");s.Append(frame).Append(",\"time\":").Append(N(time)).Append(",\"body\":").Append(BodySample(c)).Append(",\"bones\":[");bool sep=false;
            foreach(Transform bone in c.bones)
            {if(sep)s.Append(',');sep=true;s.Append("{\"position\":").Append(V3(bone.localPosition)).Append(",\"rotation\":").Append(V4(bone.localRotation)).Append(",\"scale\":").Append(V3(bone.localScale)).Append('}');}
            s.Append("],\"meshes\":[");sep=false;
            foreach(SkinnedMeshRenderer renderer in c.meshes)
            {
                if(sep)s.Append(',');sep=true;
                s.Append("{\"visible\":").Append(renderer.enabled && renderer.gameObject.activeInHierarchy?"true":"false").Append(",\"weights\":[");
                for(int i=0;i<renderer.sharedMesh.blendShapeCount;i++){if(i>0)s.Append(',');s.Append(N(renderer.GetBlendShapeWeight(i)/100f));}
                s.Append("]}");
            }
            s.Append("],\"materials\":[");sep=false;
            foreach(MaterialEntry entry in c.materials)
            {
                if(sep)s.Append(',');sep=true;
                Renderer renderer=entry.renderer; Material[] materials=renderer.sharedMaterials;
                if(entry.slot >= materials.Length || materials[entry.slot]==null){s.Append("null");continue;}
                Material material=materials[entry.slot];
                s.Append("{\"visible\":").Append(renderer.enabled&&renderer.gameObject.activeInHierarchy?"true":"false").Append(",\"name\":").Append(Q(material.name)).Append(",\"floats\":{");bool psep=false;
                foreach(string property in FloatProperties)if(material.HasProperty(property)){if(psep)s.Append(',');psep=true;s.Append(Q(property)).Append(':').Append(N(material.GetFloat(property)));}
                s.Append("},\"colors\":{");psep=false;
                foreach(string property in ColorProperties)if(material.HasProperty(property)){if(psep)s.Append(',');psep=true;Color color=material.GetColor(property);s.Append(Q(property)).Append(": [").Append(N(color.r)).Append(',').Append(N(color.g)).Append(',').Append(N(color.b)).Append(',').Append(N(color.a)).Append(']');}
                s.Append("},\"textures\":{");psep=false;
                foreach(string property in TextureProperties)if(material.HasProperty(property))
                {
                    if(psep)s.Append(',');psep=true;Texture texture=material.GetTexture(property);
                    s.Append(Q(property)).Append(":{\"offset\":").Append(V2(material.GetTextureOffset(property))).Append(",\"scale\":").Append(V2(material.GetTextureScale(property))).Append(",\"texture\":").Append(Q(texture==null?"":texture.name)).Append('}');
                }
                s.Append("}}");
            }
            s.Append("],\"status\":{");sep=false;object status=c.character.charInfo.fileStatus;
            foreach(string name in StatusProperties)
            {
                PropertyInfo property=status.GetType().GetProperty(name);if(property==null)continue;object value=property.GetValue(status,null);if(sep)s.Append(',');sep=true;
                s.Append(Q(name)).Append(':');if(value is bool)s.Append((bool)value?"true":"false");else s.Append(Convert.ToString(value,CultureInfo.InvariantCulture));
            }
            return s.Append("}}").ToString();
        }
        private static Transform UniqueBodyBone(Transform[] bones,string name,bool required)
        {
            Transform found=null;
            foreach(Transform bone in bones) if(bone != null && bone.name==name)
            {
                if(found != null)
                {
                    if(required)throw new InvalidOperationException("KKBridge body capture: duplicate source bone "+name+".");
                    return null;
                }
                found=bone;
            }
            if(required && found==null)throw new InvalidOperationException("KKBridge body capture: missing source bone "+name+". No body reference was fabricated.");
            return found;
        }
        private static bool Within(Transform bone,Transform root)
        {
            for(Transform current=bone;current != null;current=current.parent)if(current==root)return true;
            return false;
        }
        private static void ValidateVector(Vector3 v,string label,bool scale)
        {
            if(Single.IsNaN(v.x)||Single.IsInfinity(v.x)||Single.IsNaN(v.y)||Single.IsInfinity(v.y)||Single.IsNaN(v.z)||Single.IsInfinity(v.z)
                || (scale && (v.x<=0f||v.y<=0f||v.z<=0f)))
                throw new InvalidOperationException("KKBridge body capture: invalid "+label+".");
        }
        private static void ValidateRotation(Quaternion q,string label)
        {
            double norm=(double)q.x*q.x+(double)q.y*q.y+(double)q.z*q.z+(double)q.w*q.w;
            if(Double.IsNaN(norm)||Double.IsInfinity(norm)||norm<1e-12)
                throw new InvalidOperationException("KKBridge body capture: invalid "+label+" rotation.");
        }
        private static string RawTransform(Transform bone,Quaternion inverseRoot,Vector3 rootPosition,bool relative,bool reference,bool positiveScale)
        {
            if(bone==null)throw new InvalidOperationException("KKBridge body capture: source transform was removed during export.");
            Vector3 p=relative?inverseRoot*(bone.position-rootPosition):bone.position;
            Quaternion q=relative?inverseRoot*bone.rotation:bone.rotation;
            Vector3 scale=bone.lossyScale;
            // Root and center must have positive scale (the importer derives the scene scale from them).
            // Anchors keep the bone's real scale: ABMX can legitimately shrink a bone to 0 (e.g. faceless eyes) or mirror it.
            ValidateVector(p,bone.name+" position",false);ValidateVector(scale,bone.name+" lossyScale",positiveScale);ValidateRotation(q,bone.name);
            StringBuilder result=new StringBuilder("{\"position\":");
            result.Append(V3(p)).Append(",\"rotation\":").Append(V4(q)).Append(",\"lossyScale\":").Append(V3(scale));
            if(reference)
            {
                Vector3 rest=new Vector3(0f,1.1435f*scale.y,.055f*scale.z);
                ValidateVector(rest,"referencePosition",false);
                result.Append(",\"referencePosition\":").Append(V3(rest));
            }
            return result.Append('}').ToString();
        }
        private static string BodySample(Capture c)
        {
            if(c.bodyRoot==null)throw new InvalidOperationException("KKBridge body capture: source root was removed during export.");
            ValidateVector(c.bodyRoot.position,"root world position",false);ValidateRotation(c.bodyRoot.rotation,"root world");
            Quaternion inverseRoot=Quaternion.Inverse(c.bodyRoot.rotation);Vector3 rootPosition=c.bodyRoot.position;
            StringBuilder s=new StringBuilder("{\"root\":");
            s.Append(RawTransform(c.bodyRoot,inverseRoot,rootPosition,false,false,true)).Append(",\"center\":").Append(RawTransform(c.bodyCenter,inverseRoot,rootPosition,true,true,true)).Append(",\"anchors\":{");
            bool sep=false;
            foreach(KeyValuePair<string,Transform> anchor in c.bodyAnchors)
            {if(sep)s.Append(',');sep=true;s.Append(Q(anchor.Key)).Append(':').Append(RawTransform(anchor.Value,inverseRoot,rootPosition,true,false,false));}
            return s.Append("}}").ToString();
        }
        private static string N(float n){return Single.IsNaN(n)||Single.IsInfinity(n)?"0":n.ToString("R",CultureInfo.InvariantCulture);}
        private static string V2(Vector2 v){return "["+N(v.x)+","+N(v.y)+"]";}
        private static string V3(Vector3 v){return "["+N(v.x)+","+N(v.y)+","+N(v.z)+"]";}
        private static string V4(Quaternion v){return "["+N(v.x)+","+N(v.y)+","+N(v.z)+","+N(v.w)+"]";}
        private static string Q(string value)
        {
            StringBuilder s=new StringBuilder("\"");
            foreach(char ch in value??"")
            {if(ch=='"'||ch=='\\')s.Append('\\').Append(ch);else if(ch<' ')s.Append("\\u").Append(((int)ch).ToString("x4"));else s.Append(ch);}
            return s.Append('"').ToString();
        }
    }
}
