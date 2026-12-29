// The sliders of the character maker, for Blender.
// Next to every KKBP export this writes how the installed game turns the sliders of the face and the body into
// bones: the key tables of this character and, bone by bone, the sums and products the game does with them.
// Both are read from the game that is running, so nothing of the game has to come with the add-ons.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Reflection.Emit;
using System.Text;
using BepInEx.Logging;
using HarmonyLib;
using UnityEngine;

static class SliderTable
{
    public const string FileName = "KK_SliderTable.json";
    static ManualLogSource _log;

    public static void Install(ManualLogSource log)
    {
        _log = log;
        var builder = AccessTools.TypeByName("PmxBuilder");
        var target = builder == null ? null : AccessTools.Method(builder, "ExportAllDataLists");
        if (target == null) return;
        new Harmony("codex.kkbp.slidertable").Patch(target,
            postfix: new HarmonyMethod(typeof(SliderTable).GetMethod("AfterExport", BindingFlags.Static | BindingFlags.NonPublic)));
    }

    static void AfterExport(object __instance)
    {
        // Never let a failure here break KKBP's export.
        try
        {
            var field = AccessTools.Field(__instance.GetType(), "savePath");
            string folder = field == null ? null : field.GetValue(__instance) as string;
            var body = GameObject.Find("BodyTop");       // the character KKBP exports
            var cha = body == null ? null : body.GetComponentInParent<ChaControl>();
            if (cha == null || string.IsNullOrEmpty(folder) || !Directory.Exists(folder)) return;
            File.WriteAllText(Path.Combine(folder, FileName), Build(cha), new UTF8Encoding(false));
        }
        catch (Exception e)
        {
            _log.LogWarning("The table of sliders could not be exported: " + e.Message);
        }
    }

    public static string Build(ChaControl cha)
    {
        var sb = new StringBuilder("{\"format\":1,\n");
        Tables(sb, Get(cha, "sibBody"), Get(cha, "sibFace"), cha.fileFace.headId);
        sb.Append(",\n\"parents\":{");
        int count = 0;
        var seen = new HashSet<string>();
        foreach (var bone in cha.objBodyBone.GetComponentsInChildren<Transform>(true))
            if (bone.parent != null && seen.Add(bone.name))
                sb.Append(count++ > 0 ? "," : "").Append(Text(bone.name)).Append(':').Append(Text(bone.parent.name));
        sb.Append("},\n\"bind\":{");
        var skin = cha.rendBody as SkinnedMeshRenderer;
        count = 0;
        if (skin != null && skin.sharedMesh != null)
        {
            var poses = skin.sharedMesh.bindposes;
            for (int i = 0; i < skin.bones.Length && i < poses.Length; i++)
            {
                if (skin.bones[i] == null) continue;
                sb.Append(count++ > 0 ? ",\n" : "").Append(Text(skin.bones[i].name)).Append(":[");
                for (int c = 0; c < 12; c++) sb.Append(c > 0 ? "," : "").Append(Number(poses[i][c / 4, c % 4]));
                sb.Append(']');
            }
        }
        sb.Append("},\n\"bust\":{");
        object soft = Get(cha, "bustSoft"), gravity = Get(cha, "bustGravity");
        foreach (string name in new[] { "Damping", "Elasticity", "Stiffness" })
            sb.Append(Text(name.ToLower())).Append(':').Append(List((float[])Get(soft, "bust" + name))).Append(',');
        sb.Append("\"more\":").Append(First(soft)).Append(",\"gravity\":").Append(List((float[])Get(gravity, "range")));
        return sb.Append(",\"part\":").Append(First(gravity)).Append("}}\n").ToString();
    }

    /// <summary>The key tables and the rules of a body and a head.</summary>
    public static void Tables(StringBuilder sb, object body, object face, int head)
    {
        sb.Append("\"sources\":[").Append(Sources(body)).Append(',').Append(Sources(face)).Append("],\n\"body\":").Append(Sliders(body));
        sb.Append(",\n\"face\":{\"").Append(head.ToString("00")).Append("\":").Append(Sliders(face)).Append("},\n\"correct\":[");
        var list = (Array)Get(body, "correctValue");
        for (int i = 0; i < list.Length; i++)
        {
            object item = list.GetValue(i);
            sb.Append(i > 0 ? "," : "").Append('[');
            for (int c = 0; c < 9; c++) sb.Append(c > 0 ? "," : "").Append(Number(item == null ? 0f : Channel(item, c)));
            sb.Append(']');
        }
        sb.Append("],\n\"rules\":{\"body\":[").Append(new Reader(body, 0).Read("Update", "UpdateAlways")).Append(",\n");
        sb.Append(new Reader(body, 1).Read("Update", "UpdateAlways")).Append("],\n\"face\":[");
        sb.Append(new Reader(face, 0).Read("Update")).Append(",\n").Append(new Reader(face, 1).Read("Update")).Append("]}");
    }

    static string List(float[] values) { return "[" + string.Join(",", Array.ConvertAll(values, Number)) + "]"; }

    /// <summary>The first number of the game's own calculation of the bust.</summary>
    static string First(object bust)
    {
        foreach (var line in PatchProcessor.GetOriginalInstructions(AccessTools.Method(bust.GetType(), "ReCalc")))
            if (line.opcode == OpCodes.Ldc_R4) return Number((float)line.operand);
        throw new Exception("the bust of this game is different");
    }

    // ------------------------------------------------------------ the key tables
    static int Sources(object shape) { return ((IDictionary)Get(shape, "dictSrc")).Count; }

    /// <summary>For every slider, the values it moves: [source, channel (3 of position, 3 of turn, 3 of size), keys].</summary>
    static string Sliders(object shape)
    {
        var sliders = (IDictionary)Get(shape, "dictCategory");
        var keys = (IDictionary)Get(Get(shape, "anmKeyInfo"), "dictInfo");
        var sb = new StringBuilder("[");
        for (int slider = 0; slider < sliders.Count; slider++)
        {
            sb.Append(slider > 0 ? ",\n" : "").Append('[');
            bool first = true;
            foreach (object item in (IEnumerable)sliders[slider])
            {
                var use = (bool[][])Get(item, "use");
                var list = (IList)keys[(string)Get(item, "name")];
                if (list == null) continue;
                for (int channel = 0; channel < 9; channel++)
                {
                    if (!use[channel / 3][channel % 3]) continue;
                    sb.Append(first ? "" : ",").Append('[').Append((int)Get(item, "id")).Append(',').Append(channel).Append(",[");
                    first = false;
                    for (int key = 0; key < list.Count; key++)
                    {
                        var vector = (Vector3)Get(list[key], channel < 3 ? "pos" : channel < 6 ? "rot" : "scl");
                        sb.Append(key > 0 ? "," : "").Append(Number(vector[channel % 3]));
                    }
                    sb.Append("]]");
                }
            }
            sb.Append(']');
        }
        return sb.Append(']').ToString();
    }

    static float Channel(object bone, int channel)
    {
        return ((Vector3)Get(bone, channel < 3 ? "vctPos" : channel < 6 ? "vctRot" : "vctScl"))[channel % 3];
    }

    static object Get(object item, string name)
    {
        for (var type = item.GetType(); type != null; type = type.BaseType)
        {
            var field = type.GetField(name, AccessTools.all) ?? type.GetField("<" + name + ">k__BackingField", AccessTools.all);
            if (field != null) return field.GetValue(item);
        }
        throw new Exception(item.GetType().Name + " has no " + name);
    }

    public static string Number(float value) { return value.ToString("0.#######", CultureInfo.InvariantCulture); }

    public static string Text(string text) { return "\"" + text.Replace("\\", "\\\\").Replace("\"", "\\\"") + "\""; }

    // ------------------------------------------------------------ the sums and products of each bone
    /// <summary>Follows a method of the game without running it and notes what it would write in each bone.
    /// ["S",source,channel] a value of the tables, ["C",place,channel] a correction of the second body, ["P",axis] the
    /// size of the bone above, ["+",a,b]..., ["&lt;",a,b,x,y] x if a is less than b and y if not.</summary>
    class Reader
    {
        class Sum { public string Text; }                                  // a number that depends on the sliders
        class Item { public string Kind; public int Index; }               // a bone of the tables
        class Vector { public string Kind; public int Index, First; }      // its position, turn or size
        class Local { public int Index; }                                  // the address of a local variable

        readonly object _shape;
        readonly int _type;
        readonly IDictionary _bones;
        readonly Type _names;
        readonly Dictionary<string, SortedDictionary<int, string>> _result = new Dictionary<string, SortedDictionary<int, string>>();
        readonly List<string> _order = new List<string>();
        List<CodeInstruction> _code;
        Dictionary<Label, int> _labels;
        object[] _locals;

        public Reader(object shape, int type)
        {
            _shape = shape;
            _type = type;
            _bones = (IDictionary)Get(shape, "dictDst");
            _names = shape.GetType().GetNestedType("DstName", AccessTools.all) ?? shape.GetType().GetNestedType("DstBoneName", AccessTools.all);
        }

        public string Read(params string[] methods)
        {
            foreach (string name in methods)
            {
                var method = AccessTools.Method(_shape.GetType(), name);
                _code = PatchProcessor.GetOriginalInstructions(method);
                _labels = new Dictionary<Label, int>();
                for (int i = 0; i < _code.Count; i++) foreach (var label in _code[i].labels) _labels[label] = i;
                _locals = new object[method.GetMethodBody().LocalVariables.Count];
                Run(0, -1, new Stack<object>());
            }
            var sb = new StringBuilder("{");
            for (int i = 0; i < _order.Count; i++)
            {
                sb.Append(i > 0 ? ",\n" : "").Append(SliderTable.Text(_order[i])).Append(":{");
                int count = 0;
                foreach (var pair in _result[_order[i]]) sb.Append(count++ > 0 ? "," : "").Append('"').Append(pair.Key).Append("\":").Append(pair.Value);
                sb.Append('}');
            }
            return sb.Append('}').ToString();
        }

        void Write(object bone, int channel, object value)
        {
            var item = bone as Item;
            string name;
            if (item != null)
            {
                object info = _bones.Contains(item.Index) ? _bones[item.Index] : null;
                var transform = info == null ? null : (Transform)Get(info, "trfBone");
                name = transform != null ? transform.name : Enum.GetName(_names, item.Index);
            }
            else name = ((Transform)bone).name;
            SortedDictionary<int, string> channels;
            if (!_result.TryGetValue(name, out channels))
            {
                _result[name] = channels = new SortedDictionary<int, string>();
                _order.Add(name);
            }
            channels[channel] = Say(value);
        }

        static string Say(object value)
        {
            var sum = value as Sum;
            return sum != null ? sum.Text : Number(Convert.ToSingle(value));
        }

        static object Join(string sign, object a, object b)
        {
            if (a is float && b is float)
            {
                float x = (float)a, y = (float)b;
                return sign == "+" ? x + y : sign == "-" ? x - y : sign == "*" ? x * y : x / y;
            }
            return new Sum { Text = "[\"" + sign + "\"," + Say(a) + "," + Say(b) + "]" };
        }

        static bool True(object value)
        {
            if (value is bool) return (bool)value;
            if (value is int) return (int)value != 0;
            return value is UnityEngine.Object ? (UnityEngine.Object)value != null : value != null;
        }

        /// <summary>The instruction carries its number in the name (ldloc.0, ldc.i4.5).</summary>
        static bool Ends(string name) { return char.IsDigit(name[name.Length - 1]) && name != "ldc.i4"; }

        static int LocalIndex(object operand)
        {
            var local = operand as LocalVariableInfo;
            return local != null ? local.LocalIndex : Convert.ToInt32(operand);
        }

        /// <summary>From one instruction to another, or to the end. Returns where it stopped.</summary>
        int Run(int at, int end, Stack<object> stack)
        {
            while (at != end && at < _code.Count)
            {
                var line = _code[at++];
                string name = line.opcode.Name;
                if (name == "ret") return at;
                if (name == "nop") continue;
                if (name == "ldarg.0") stack.Push(_shape);
                else if (name.StartsWith("ldc.i4")) stack.Push(name == "ldc.i4.m1" ? -1 : Ends(name) ? name[7] - '0' : Convert.ToInt32(line.operand));
                else if (name == "ldc.r4") stack.Push((float)line.operand);
                else if (name.StartsWith("ldloca")) stack.Push(new Local { Index = LocalIndex(line.operand) });
                else if (name.StartsWith("ldloc")) stack.Push(_locals[Ends(name) ? name[6] - '0' : LocalIndex(line.operand)]);
                else if (name.StartsWith("stloc")) _locals[Ends(name) ? name[6] - '0' : LocalIndex(line.operand)] = stack.Pop();
                else if (name == "add" || name == "sub" || name == "mul" || name == "div")
                {
                    object b = stack.Pop(), a = stack.Pop();
                    stack.Push(Join(name == "add" ? "+" : name == "sub" ? "-" : name == "mul" ? "*" : "/", a, b));
                }
                else if (name == "neg") stack.Push(Join("-", 0f, stack.Pop()));
                else if (name == "and") { int b = (int)stack.Pop(), a = (int)stack.Pop(); stack.Push(a & b); }
                else if (name == "ldlen") stack.Push(((Array)stack.Pop()).Length);
                else if (name == "conv.i4") { }
                else if (name == "ldelem.ref")
                {
                    int index = (int)stack.Pop();
                    object list = stack.Pop();
                    stack.Push(list is Transform[] ? (object)((Transform[])list)[index] : new Item { Kind = "C", Index = index });
                }
                else if (name == "ldfld" || name == "ldflda") stack.Push(Field((FieldInfo)line.operand, stack.Pop()));
                else if (name == "call" || name == "callvirt") Call((MethodInfo)line.operand, stack);
                else if (name.StartsWith("br") && line.opcode.FlowControl == FlowControl.Branch) at = _labels[(Label)line.operand];
                else if (name.StartsWith("brtrue")) { if (True(stack.Pop())) at = _labels[(Label)line.operand]; }
                else if (name.StartsWith("brfalse")) { if (!True(stack.Pop())) at = _labels[(Label)line.operand]; }
                else if (name.StartsWith("bne.un")) { int b = (int)stack.Pop(), a = (int)stack.Pop(); if (a != b) at = _labels[(Label)line.operand]; }
                else if (name.StartsWith("blt") || name.StartsWith("bge") || name.StartsWith("bgt") || name.StartsWith("ble")) at = Choice(name.Substring(0, 3), (Label)line.operand, at, stack);
                else throw new Exception("unknown step " + line);
            }
            return at;
        }

        /// <summary>a ? x : y with numbers that depend on the sliders: both are followed and both are kept.</summary>
        int Choice(string sign, Label other, int at, Stack<object> stack)
        {
            object b = stack.Pop(), a = stack.Pop();
            int jump = _labels[other];
            if (_code[jump - 1].opcode.FlowControl != FlowControl.Branch) throw new Exception("unknown choice");
            int end = _labels[(Label)_code[jump - 1].operand];
            Run(at, jump - 1, stack);
            object stay = stack.Pop();
            Run(jump, end, stack);
            object go = stack.Pop();
            bool less = sign == "blt" || sign == "bge";             // bge and ble are the other two the other way round
            object first = less ? a : b, second = less ? b : a;
            object yes = sign == "blt" || sign == "bgt" ? go : stay, no = sign == "blt" || sign == "bgt" ? stay : go;
            stack.Push(new Sum { Text = "[\"<\"," + Say(first) + "," + Say(second) + "," + Say(yes) + "," + Say(no) + "]" });
            return end;
        }

        object Field(FieldInfo field, object owner)
        {
            var local = owner as Local;
            if (local != null) owner = _locals[local.Index];
            var vector = owner as Vector;
            if (vector != null)
            {
                int channel = vector.First + (field.Name == "x" ? 0 : field.Name == "y" ? 1 : 2);
                return new Sum { Text = "[\"" + vector.Kind + "\"," + (vector.Kind == "P" ? "" : vector.Index + ",") + channel + "]" };
            }
            var item = owner as Item;
            if (item != null)
                return field.Name == "trfBone" ? (object)item
                    : new Vector { Kind = item.Kind, Index = item.Index, First = field.Name == "vctPos" ? 0 : field.Name == "vctRot" ? 3 : 6 };
            if (field.Name == "updateMask") return -1;               // everything, not only what changed last
            return field.GetValue(owner);
        }

        void Call(MethodInfo method, Stack<object> stack)
        {
            var values = new object[method.GetParameters().Length];
            for (int i = values.Length - 1; i >= 0; i--) values[i] = stack.Pop();
            if (!method.IsStatic) stack.Pop();
            switch (method.Name)
            {
                case "get_InitEnd": stack.Push(true); return;
                case "get_Count": stack.Push(1); return;
                case "get_typeBone": stack.Push(_type); return;
                case "op_Implicit": stack.Push(True(values[0])); return;
                case "get_Item": stack.Push(new Item { Kind = "S", Index = (int)values[0] }); return;
                case "TryGetValue": _locals[((Local)values[1]).Index] = new Item { Kind = "D", Index = (int)values[0] }; stack.Push(true); return;
                case "get_parent": stack.Push(new Item { Kind = "P" }); return;
                case "get_lossyScale": stack.Push(new Vector { Kind = "P" }); return;
                case "SetLocalPositionX": Write(values[0], 0, values[1]); return;
                case "SetLocalPositionY": Write(values[0], 1, values[1]); return;
                case "SetLocalPositionZ": Write(values[0], 2, values[1]); return;
                case "SetLocalPosition": for (int i = 0; i < 3; i++) Write(values[0], i, values[i + 1]); return;
                case "SetLocalRotation": for (int i = 0; i < 3; i++) Write(values[0], 3 + i, values[i + 1]); return;
                case "SetLocalScale": for (int i = 0; i < 3; i++) Write(values[0], 6 + i, values[i + 1]); return;
            }
            throw new Exception("unknown call " + method.Name);
        }
    }
}
