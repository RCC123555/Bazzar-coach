using System;
using System.Collections.Generic;
using System.Reflection;
using BepInEx.Logging;
using HarmonyLib;

namespace BazaarCoach
{
    /// <summary>
    /// Chinese card names without shipping a dictionary: the game's own
    /// LocalizationService translates keys at runtime, so we capture its instance
    /// with a Harmony postfix and translate our catalog keys locally.
    /// Never throws: if patching fails the HUD falls back to English only.
    /// </summary>
    internal static class Localizer
    {
        private static object _svc;
        private static MethodInfo _tryGetText;
        private static readonly Dictionary<string, string> Zh = new Dictionary<string, string>(256);

        public static bool Ready => _svc != null && _tryGetText != null;
        public static int Count => Zh.Count;

        public static void Install(Harmony harmony, ManualLogSource log)
        {
            try
            {
                var t = Reflect.FindType("TheBazaar.Localization.LocalizationService", "LocalizationService");
                if (t == null) { log.LogWarning("zh: LocalizationService type not found"); return; }
                var m = t.GetMethod("TryGetText", BindingFlags.Public | BindingFlags.Instance,
                                    null, new[] { typeof(string), typeof(string).MakeByRefType() }, null);
                if (m == null)
                {
                    log.LogWarning("zh: TryGetText(string, out string) not found");
                    return;
                }
                _tryGetText = m;
                var postfix = typeof(Localizer).GetMethod("Capture", BindingFlags.Static | BindingFlags.NonPublic);
                harmony.Patch(m, postfix: new HarmonyMethod(postfix));
                log.LogInfo("zh: patched " + t.FullName + ".TryGetText");
            }
            catch (Exception e)
            {
                log.LogWarning("zh: install failed: " + e.GetType().Name + ": " + e.Message);
            }
        }

        private static void Capture(object __instance)
        {
            if (__instance != null) _svc = __instance;
        }

        /// <summary>Translate one catalog key on the main thread; false if not ready.</summary>
        public static bool Translate(string key, out string zh)
        {
            zh = null;
            if (string.IsNullOrEmpty(key) || _svc == null || _tryGetText == null) return false;
            try
            {
                var args = new object[] { key, null };
                if (!(bool)_tryGetText.Invoke(_svc, args)) return false;
                zh = args[1] as string;
                if (string.IsNullOrEmpty(zh) || zh == key) return false;
                Zh[key] = zh;
                return true;
            }
            catch { return false; }
        }

        public static string Get(string key)
        {
            if (string.IsNullOrEmpty(key)) return null;
            return Zh.TryGetValue(key, out var v) ? v : null;
        }
    }
}
