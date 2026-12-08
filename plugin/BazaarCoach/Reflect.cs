using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text;

namespace BazaarCoach
{
    /// <summary>Reflection helpers that never throw: every lookup is best-effort.</summary>
    internal static class Reflect
    {
        private const BindingFlags All = BindingFlags.Public | BindingFlags.NonPublic
                                         | BindingFlags.Instance | BindingFlags.Static
                                         | BindingFlags.FlattenHierarchy;

        public static IEnumerable<Type> AllTypes()
        {
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                Type[] types;
                try { types = asm.GetTypes(); }
                catch (ReflectionTypeLoadException e) { types = e.Types.Where(t => t != null).ToArray(); }
                catch { continue; }
                foreach (var t in types) yield return t;
            }
        }

        private static readonly Dictionary<string, Type> FoundTypes = new Dictionary<string, Type>();
        private static readonly Dictionary<string, float> MissUntil = new Dictionary<string, float>();
        private static readonly object TypeLock = new object();

        /// <summary>
        /// Cached type lookup. Scanning every assembly is expensive (Unity has thousands of
        /// types), so hits are cached forever and misses for 30s; never call the raw scan
        /// from Update().
        /// </summary>
        public static Type FindType(params string[] names)
        {
            var key = string.Join("|", names);
            lock (TypeLock)
            {
                if (FoundTypes.TryGetValue(key, out var hit)) return hit;
                if (MissUntil.TryGetValue(key, out var until) && UnityEngine.Time.realtimeSinceStartup < until) return null;
                foreach (var t in AllTypes())
                {
                    if (t == null) continue;
                    if (names.Any(n => t.Name == n || t.FullName == n))
                    {
                        FoundTypes[key] = t;
                        return t;
                    }
                }
                MissUntil[key] = UnityEngine.Time.realtimeSinceStartup + 30f;
                return null;
            }
        }

        public static object Get(object obj, params string[] names)
        {
            if (obj == null) return null;
            foreach (var n in names)
            {
                try
                {
                    var t = obj.GetType();
                    var p = t.GetProperty(n, All);
                    if (p != null && p.CanRead && p.GetIndexParameters().Length == 0)
                        return p.GetValue(obj);
                    var f = t.GetField(n, All);
                    if (f != null) return f.GetValue(obj);
                    var m = t.GetMethods(All).FirstOrDefault(x => x.Name == n && x.GetParameters().Length == 0);
                    if (m != null) return m.Invoke(obj, null);
                }
                catch { }
            }
            return null;
        }

        /// <summary>Case-insensitive first readable member whose name contains the token.</summary>
        public static object GetLoose(object obj, params string[] tokens)
        {
            if (obj == null) return null;
            foreach (var tok in tokens)
            {
                foreach (var m in obj.GetType().GetMembers(All))
                {
                    if (m.Name.IndexOf(tok, StringComparison.OrdinalIgnoreCase) < 0) continue;
                    try
                    {
                        if (m is PropertyInfo p && p.CanRead && p.GetIndexParameters().Length == 0)
                            return p.GetValue(obj);
                        if (m is FieldInfo f) return f.GetValue(obj);
                    }
                    catch { }
                }
            }
            return null;
        }

        public static object Call(object obj, params string[] names)
        {
            if (obj == null) return null;
            foreach (var n in names)
            {
                try
                {
                    var m = obj.GetType().GetMethods(All).FirstOrDefault(x =>
                        x.Name == n && x.GetParameters().Length == 0 && !x.IsGenericMethod);
                    if (m != null) return m.Invoke(obj, null);
                }
                catch { }
            }
            return null;
        }

        public static object GetStatic(Type t, params string[] names)
        {
            if (t == null) return null;
            foreach (var n in names)
            {
                try
                {
                    var p = t.GetProperty(n, All);
                    if (p != null && p.CanRead && p.GetIndexParameters().Length == 0) return p.GetValue(null);
                    var f = t.GetField(n, All);
                    if (f != null) return f.GetValue(null);
                }
                catch { }
            }
            return null;
        }

        public static string Str(object v)
        {
            if (v == null) return null;
            if (v is string s) return s;
            if (v.GetType().IsEnum) return v.ToString();
            return v.ToString();
        }

        public static int? Int(object v)
        {
            if (v == null) return null;
            try
            {
                if (v is int i) return i;
                if (v is long l) return (int)l;
                if (v is float f) return (int)f;
                if (v is double d) return (int)d;
                if (v is Enum) return Convert.ToInt32(v);
                return int.Parse(v.ToString());
            }
            catch { return null; }
        }

        public static IEnumerable<object> Items(object collection)
        {
            if (collection == null || collection is string) yield break;
            if (collection is IEnumerable e)
            {
                foreach (var o in e) yield return o;
                yield break;
            }
            foreach (var name in new[] { "Items", "Placements", "Cards", "Entries", "Options", "Choices", "Offers" })
            {
                var inner = Get(collection, name);
                if (inner != null && inner is IEnumerable e2 && !(inner is string))
                {
                    foreach (var o in e2) yield return o;
                    yield break;
                }
            }
        }

        public static bool IsSimple(object v)
        {
            if (v == null) return true;
            var t = v.GetType();
            return t.IsPrimitive || t.IsEnum || v is string || v is decimal || v is DateTime;
        }

        public static string Dump(object obj, int depth, int maxMembers)
        {
            var sb = new StringBuilder();
            var seen = new HashSet<object>(new RefEq());
            DumpInto(sb, obj, depth, 0, seen, maxMembers);
            return sb.ToString();
        }

        public static string Dump(object obj) => Dump(obj, 2, 120);

        private sealed class RefEq : IEqualityComparer<object>
        {
            public new bool Equals(object a, object b) => ReferenceEquals(a, b);
            public int GetHashCode(object o) => System.Runtime.CompilerServices.RuntimeHelpers.GetHashCode(o);
        }

        private static void DumpInto(StringBuilder sb, object obj, int depth, int indent, HashSet<object> seen, int maxMembers)
        {
            var pad = new string(' ', indent);
            if (obj == null) { sb.AppendLine(pad + "null"); return; }
            var t = obj.GetType();
            sb.AppendLine(pad + "[" + t.FullName + "] " + Short(obj));
            if (depth <= 0 || t.IsPrimitive || t.IsEnum || obj is string || obj is decimal) return;
            if (!seen.Add(obj)) { sb.AppendLine(pad + "  <cycle>"); return; }
            int n = 0;
            foreach (var m in t.GetMembers(All))
            {
                if (n++ > maxMembers) { sb.AppendLine(pad + "  ..."); break; }
                object v;
                try
                {
                    if (m is PropertyInfo p)
                    {
                        if (!p.CanRead || p.GetIndexParameters().Length > 0) continue;
                        v = p.GetValue(obj);
                    }
                    else if (m is FieldInfo f) v = f.GetValue(obj);
                    else continue;
                }
                catch (Exception e) { sb.AppendLine(pad + "  " + m.Name + " = <" + e.GetType().Name + ">"); continue; }
                if (IsSimple(v)) sb.AppendLine(pad + "  " + m.Name + " = " + Short(v));
                else
                {
                    sb.AppendLine(pad + "  " + m.Name + " : " + v.GetType().Name);
                    if (depth > 1) DumpInto(sb, v, depth - 1, indent + 4, seen, maxMembers);
                }
            }
        }

        private static string Short(object v)
        {
            if (v == null) return "null";
            var s = v.ToString();
            if (s.Length > 120) s = s.Substring(0, 117) + "...";
            return s;
        }
    }
}
