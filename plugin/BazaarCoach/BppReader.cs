using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using Newtonsoft.Json.Linq;

namespace BazaarCoach
{
    /// <summary>
    /// Reads the live run through BazaarPlusPlus' public service host
    /// (BazaarPlusPlus.Patches.BppPatchHost.Services), which exposes
    /// IRunSnapshotProbe / IEncounterStateProbe / IGameStateProbe.
    /// Pure reflection: no compile-time dependency on BPP.
    /// </summary>
    internal sealed class BppReader
    {
        private static readonly BepInEx.Logging.ManualLogSource L = BepInEx.Logging.Logger.CreateLogSource("BazaarCoach.Bpp");
        private Type _hostType;
        private object _services;
        private int _refreshFails;
        private float _nextRetryAt;

        public bool Available => _services != null;

        public string LastError { get; private set; }

        private bool Refresh()
        {
            if (_services != null) return true;
            if (_refreshFails > 20)
            {
                if (UnityEngine.Time.realtimeSinceStartup < _nextRetryAt) return false;
                _refreshFails = 0; // retry after backoff (BPP may initialize later)
            }
            try
            {
                if (_hostType == null) _hostType = FindServiceHost();
                if (_hostType == null) { Fail("BppPatchHost not found"); return false; }
                _services = Reflect.GetStatic(_hostType, "Services", "Instance", "Current");
                if (_services == null) { Fail("BppPatchHost.Services null"); return false; }
                return true;
            }
            catch (Exception e) { Fail(e.GetType().Name + ": " + e.Message); return false; }
        }

        private void Fail(string why)
        {
            _refreshFails++;
            if (why != LastError || _refreshFails == 1) L.LogWarning("bpp unavailable: " + why);
            LastError = why;
            _nextRetryAt = UnityEngine.Time.realtimeSinceStartup + 30f;
        }

        /// <summary>
        /// BppPatchHost is not reliably present in the loaded type list (it may be
        /// non-public or the assembly may fail GetTypes), so try assembly.GetType first,
        /// then any static member returning IBppServices.
        /// </summary>
        private static Type FindServiceHost()
        {
            var candidates = new[]
            {
                "BazaarPlusPlus.Patches.BppPatchHost",
                "BazaarPlusPlus.DesktopComposition",
                "BazaarPlusPlus.BppPatchHost"
            };
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                var an = asm.GetName().Name ?? "";
                if (an.IndexOf("BazaarPlusPlus", StringComparison.OrdinalIgnoreCase) < 0) continue;
                foreach (var cn in candidates)
                {
                    try { var t = asm.GetType(cn, false); if (t != null) return t; } catch { }
                }
            }
            // last resort: any static property/field whose type is IBppServices
            var svcType = Reflect.FindType("IBppServices");
            if (svcType == null) return null;
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                Type[] types;
                try { types = asm.GetTypes(); }
                catch (System.Reflection.ReflectionTypeLoadException e) { types = e.Types.Where(t => t != null).ToArray(); }
                catch { continue; }
                foreach (var t in types)
                {
                    try
                    {
                        foreach (var p in t.GetProperties(System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static))
                            if (svcType.IsAssignableFrom(p.PropertyType)) return t;
                        foreach (var f in t.GetFields(System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static))
                            if (svcType.IsAssignableFrom(f.FieldType)) return t;
                    }
                    catch { }
                }
            }
            return null;
        }

        public string Diagnose()
        {
            var ok = Refresh();
            return "host=" + (_hostType == null ? "null" : _hostType.FullName) +
                   " services=" + (_services == null ? "null" : _services.GetType().FullName) +
                   " attempts=" + _refreshFails + " lastError=" + (LastError ?? "-");
        }

        public JObject Read()
        {
            if (!Refresh()) return null;
            var jo = new JObject();
            bool any = false;

            var services = _services;
            var runSnap = Safe(() => Reflect.Get(services, "RunSnapshot")) as object;
            var statsType = Reflect.FindType("PlayerStatsSnapshot");
            var basicsType = Reflect.FindType("RunBasicsSnapshot");

            var basics = Probe(runSnap, "TryGetRunBasics", basicsType);
            if (basics != null)
            {
                jo["hero"] = MapHero(Reflect.Str(Reflect.GetLoose(basics, "Hero")));
                jo["day"] = Reflect.Int(Reflect.GetLoose(basics, "Day"));
                jo["hour"] = Reflect.Int(Reflect.GetLoose(basics, "Hour"));
                jo["victories"] = Reflect.Int(Reflect.GetLoose(basics, "Victories"));
                jo["losses"] = Reflect.Int(Reflect.GetLoose(basics, "Losses"));
                jo["game_mode"] = Reflect.Str(Reflect.GetLoose(basics, "GameMode"));
                any = true;
            }

            var stats = Probe(runSnap, "TryGetPlayerStats", statsType);
            if (stats != null)
            {
                jo["gold"] = Reflect.Int(Reflect.GetLoose(stats, "Gold"));
                jo["prestige"] = Reflect.Int(Reflect.GetLoose(stats, "Prestige"));
                jo["level"] = Reflect.Int(Reflect.GetLoose(stats, "Level"));
                jo["income"] = Reflect.Int(Reflect.GetLoose(stats, "Income"));
                jo["max_health"] = Reflect.Int(Reflect.GetLoose(stats, "MaxHealth"));
                any = true;
            }

            var enc = Safe(() => Reflect.Get(services, "EncounterState"));
            if (enc != null)
            {
                var outcome = Safe(() => Reflect.Call(enc, "GetEncounterIdsOutcome"));
                var ok = Safe(() => Reflect.GetLoose(outcome, "IsSuccess"));
                if (ok is bool okb && okb)
                {
                    var snap = Safe(() => Reflect.GetLoose(outcome, "Snapshot"));
                    if (snap != null)
                    {
                        var enc2 = new JObject
                        {
                            ["id"] = Reflect.Str(Reflect.GetLoose(snap, "CurrentEncounterId")),
                            ["template_id"] = Reflect.Str(Reflect.GetLoose(snap, "CurrentEncounterTemplateId")),
                            ["is_choice"] = Reflect.GetLoose(snap, "IsChoiceState") as bool? ?? false,
                            ["is_selection"] = Reflect.GetLoose(snap, "IsSelectionState") as bool? ?? false
                        };
                        var ids = Safe(() => Reflect.GetLoose(snap, "ChoiceSelectionEntryIds"));
                        var tpl = Safe(() => Reflect.GetLoose(snap, "ChoiceSelectionTemplateIds"));
                        var arrIds = new JArray();
                        foreach (var x in Reflect.Items(ids)) arrIds.Add(Reflect.Str(x));
                        var arrTpl = new JArray();
                        foreach (var x in Reflect.Items(tpl)) arrTpl.Add(Reflect.Str(x));
                        if (arrIds.Count > 0) enc2["entry_ids"] = arrIds;
                        if (arrTpl.Count > 0) enc2["template_ids"] = arrTpl;
                        jo["encounter"] = enc2;
                        any = true;
                    }
                }
            }

            var gsp = Safe(() => Reflect.Get(services, "GameStateProbe"));
            if (gsp != null)
            {
                var inRun = Safe(() => Reflect.Call(gsp, "ComputeIsInGameRun"));
                if (inRun is bool ir) { jo["in_run"] = ir; any = true; }
            }

            if (!any) return null;
            jo["source"] = "bpp";
            return jo;
        }

        private static object Probe(object probe, string method, Type snapshotType)
        {
            if (probe == null || snapshotType == null) return null;
            try
            {
                var m = probe.GetType().GetMethods(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance)
                    .FirstOrDefault(x => x.Name == method && x.GetParameters().Length == 1);
                if (m == null) return null;
                var snap = Activator.CreateInstance(snapshotType);
                var args = new object[] { snap };
                var r = m.Invoke(probe, args);
                if (r is bool ok && ok) return args[0];
                L.LogInfo("bpp probe " + method + " -> false");
            }
            catch (Exception e) { L.LogWarning("bpp probe " + method + " failed: " + e.GetType().Name + " " + e.Message); }
            return null;
        }

        private static object Safe(Func<object> f)
        {
            try { return f(); } catch { return null; }
        }

        /// <summary>BPP reports EHero as enum name (e.g. "Mak"); keep our canonical names.</summary>
        private static string MapHero(string raw)
        {
            if (string.IsNullOrEmpty(raw)) return null;
            var n = raw.Trim();
            if (n.Equals("Dragons", StringComparison.OrdinalIgnoreCase)) return "TheDragons";
            if (n.Equals("Pygmalien", StringComparison.OrdinalIgnoreCase)) return "Pygmalien";
            foreach (var h in new[] { "Dooley", "Jules", "Karnok", "Mak", "Pygmalien", "Stelle", "TheDragons", "Vanessa" })
                if (n.Equals(h, StringComparison.OrdinalIgnoreCase)) return h;
            return n;
        }
    }
}
