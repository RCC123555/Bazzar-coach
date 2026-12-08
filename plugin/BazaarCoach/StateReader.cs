using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using Newtonsoft.Json.Linq;

namespace BazaarCoach
{
    /// <summary>
    /// Best-effort reader of the live run state. Client/state type names are discovered at
    /// runtime (see Probe) because the game's namespaces are not documented.
    /// </summary>
    internal sealed class StateReader
    {
        private static readonly string[] ClientNameHints = { "GameClient", "BazaarClient" };
        private static readonly string[] StateNameHints = { "RunState", "RunStateMachine" };

        private Type _clientType;
        private object _client;
        private readonly BppReader _bpp = new BppReader();

        public BppReader Bpp => _bpp;

        public Type ClientType => _clientType;
        public object Client => _client;
        public string LastError { get; private set; }

        private static IEnumerable<Assembly> GameAssemblies()
        {
            foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
            {
                var n = a.GetName().Name ?? "";
                if (n.StartsWith("Bazaar") || n == "Assembly-CSharp" || n.StartsWith("Unity.RenderPipelines"))
                    yield return a;
            }
        }

        private static IEnumerable<Type> SafeTypes(Assembly a)
        {
            try { return a.GetTypes(); }
            catch (ReflectionTypeLoadException e) { return e.Types.Where(t => t != null); }
            catch { return Array.Empty<Type>(); }
        }

        private float _nextFallback;

        public Type DiscoverClientType()
        {
            if (_nextFallback == 0f) _nextFallback = UnityEngine.Time.realtimeSinceStartup;
            foreach (var t in GameAssemblies().SelectMany(SafeTypes))
            {
                var n = t.Name;
                if (t.IsInterface || t.IsAbstract) continue;
                if (ClientNameHints.Any(h => n.Equals(h, StringComparison.OrdinalIgnoreCase) ||
                                             n.EndsWith("GameClient", StringComparison.OrdinalIgnoreCase)))
                    return t;
            }
            return null;
        }

        public object ResolveClient()
        {
            if (_client != null) return _client;
            if (_clientType == null) _clientType = DiscoverClientType();
            if (_clientType == null) { LastError = "client type not found"; return null; }
            _client = Reflect.GetStatic(_clientType, "Instance", "Current", "Singleton", "instance", "_instance");
            if (_client == null)
            {
                try { _client = UnityEngine.Object.FindObjectOfType(_clientType); } catch { }
            }
            if (_client == null) LastError = "client instance not found (" + _clientType.FullName + ")";
            return _client;
        }

        public object RunState()
        {
            var c = ResolveClient();
            if (c == null) return null;
            var st = Reflect.Call(c, "GetCurrentState", "get_CurrentState", "GetRunState", "get_RunState");
            if (st == null) st = Reflect.Get(c, "CurrentState", "RunState", "State", "CurrentRunState");
            return st;
        }

        private float _nextFallbackAt;

        public string Diagnose()
        {
            string ct;
            try { ct = _clientType?.FullName ?? "null"; } catch { ct = "err"; }
            return "client_type=" + ct + " | " + _bpp.Diagnose();
        }

        public JObject Build()
        {
            var bpp = _bpp.Read();
            if (bpp != null)
            {
                var inRunTok = bpp["in_run"];
                if (inRunTok != null && inRunTok.Type == JTokenType.Boolean && !(bool)inRunTok) return null;   // menu: cheap no-op
                if (bpp["day"] != null)
                {
                    AttachShopFromEncounter(bpp);
                    AttachContext(bpp);
                    return bpp;
                }
            }
            // Reflection fallback is expensive (scene search); at most once every 5s.
            if (UnityEngine.Time.realtimeSinceStartup < _nextFallbackAt) return null;
            _nextFallbackAt = UnityEngine.Time.realtimeSinceStartup + 5f;
            var state = RunState();
            if (state == null) return null;
            var jo = new JObject();
            jo["hero"] = HeroName(Reflect.Get(state, "Hero", "CurrentHero", "HeroName", "SelectedHero"));
            jo["day"] = Reflect.Int(Reflect.Get(state, "Day", "CurrentDay", "DayNumber"));
            jo["hour"] = Reflect.Int(Reflect.Get(state, "Hour", "CurrentHour", "HourNumber"));
            jo["gold"] = Reflect.Int(Reflect.Get(state, "Gold", "PlayerGold", "Currency", "Money"));
            jo["prestige"] = Reflect.Int(Reflect.Get(state, "Prestige", "PlayerPrestige", "PrestigePoints"));
            jo["level"] = Reflect.Int(Reflect.Get(state, "Level", "PlayerLevel", "CurrentLevel"));
            jo["income"] = Reflect.Int(Reflect.Get(state, "Income", "PlayerIncome", "GoldIncome"));

            var board = new JArray();
            foreach (var item in BoardItems(state))
            {
                var o = ItemEntry(item);
                if (o != null) board.Add(o);
            }
            jo["board"] = board;

            var shop = new JArray();
            foreach (var offer in ShopOffers(state))
            {
                var o = OfferEntry(offer, shop.Count);
                if (o != null) shop.Add(o);
            }
            jo["shop"] = shop;
            return jo;
        }

        private static string HeroName(object hero)
        {
            if (hero == null) return null;
            var s = Reflect.Str(hero);
            if (hero.GetType().IsEnum) return s;
            var n = Reflect.Get(hero, "Name", "HeroName", "InternalName", "Title", "Id");
            return Reflect.Str(n) ?? s;
        }

        private static IEnumerable<object> BoardItems(object state)
        {
            var board = Reflect.Get(state, "PlayerBoard", "Board", "PlayerInventory", "OwnedBoard");
            if (board == null) board = Reflect.Call(state, "GetPlayerBoard", "GetBoard");
            if (board == null)
            {
                var inv = Reflect.Call(state, "GetInventory");
                board = inv != null ? (Reflect.Get(inv, "Board", "PlayerBoard") ?? inv) : null;
            }
            if (board == null) yield break;
            foreach (var it in Reflect.Items(board).Take(20)) yield return it;
        }

        private static IEnumerable<object> ShopOffers(object state)
        {
            var enc = Reflect.Call(state, "GetEncounter", "GetCurrentEncounter");
            if (enc == null) enc = Reflect.Get(state, "Encounter", "CurrentEncounter", "Shop", "CurrentShop");
            var list = new List<object>();
            if (enc == null) return list;
            foreach (var o in Reflect.Items(enc).Take(6)) list.Add(o);
            return list;
        }

        private static string FirstId(object item)
        {
            return Reflect.Str(Reflect.Get(item, "TemplateId", "InternalId", "Id", "CardId", "Guid",
                                              "ItemId", "AssetId", "BaseId"));
        }

        private static string FirstName(object item)
        {
            var n = Reflect.Get(item, "Name", "DisplayName", "LocalizedName", "Title", "InternalName");
            if (n == null)
            {
                var data = Reflect.Get(item, "Data", "Card", "Template", "Base", "Definition", "Asset");
                n = data != null ? Reflect.Get(data, "Name", "DisplayName", "InternalName", "Title") : null;
            }
            return Reflect.Str(n);
        }

        /// <summary>BPP exposes the three shop templates; names are resolved by the engine catalog.</summary>
        private static void AttachShopFromEncounter(JObject jo)
        {
            try
            {
                var enc = jo["encounter"] as JObject;
                var tpl = enc?["template_ids"] as JArray;
                if (tpl == null || tpl.Count == 0) { jo["shop"] = new JArray(); return; }
                var shop = new JArray();
                for (int i = 0; i < tpl.Count && i < 3; i++)
                    shop.Add(new JObject { ["template_id"] = tpl[i], ["name"] = null, ["pos"] = i });
                jo["shop"] = shop;
            }
            catch { jo["shop"] = new JArray(); }
        }

        /// <summary>Where are we: shop shelf, event/selection, or unknown.</summary>
        private static void AttachContext(JObject jo)
        {
            try
            {
                var enc = jo["encounter"] as JObject;
                bool sel = enc?["is_selection"]?.Type == JTokenType.Boolean && (bool)enc["is_selection"];
                bool choice = enc?["is_choice"]?.Type == JTokenType.Boolean && (bool)enc["is_choice"];
                var shop = jo["shop"] as JArray;
                jo["context"] = (sel || choice) ? "event" : (shop != null && shop.Count > 0 ? "shop" : "unknown");
            }
            catch { jo["context"] = "unknown"; }
        }

        private static JObject ItemEntry(object item)
        {
            if (item == null) return null;
            var id = FirstId(item);
            var name = FirstName(item);
            if (id == null && name == null) return null;
            return new JObject
            {
                ["template_id"] = id,
                ["name"] = name,
                ["tier"] = Reflect.Str(Reflect.Get(item, "Tier", "Level", "Quality", "Rarity")),
                ["size"] = Reflect.Str(Reflect.Get(item, "Size", "ItemSize", "Slots")),
                ["section"] = Reflect.Str(Reflect.Get(item, "Section", "Socket", "Slot")),
                ["enchant"] = Reflect.Str(Reflect.Get(item, "Enchant", "Enchantment", "Affix")),
            };
        }

        private static JObject OfferEntry(object offer, int pos)
        {
            if (offer == null) return null;
            var inner = Reflect.Get(offer, "Item", "Card", "Data", "Payload", "Value", "Result", "Offer");
            var target = inner ?? offer;
            var id = FirstId(target) ?? FirstId(offer);
            var name = FirstName(target) ?? FirstName(offer);
            var price = Reflect.Int(Reflect.Get(offer, "Price", "Cost", "BuyPrice", "GoldCost"))
                        ?? Reflect.Int(Reflect.Get(target, "Price", "Cost", "BuyPrice", "GoldCost"));
            var tier = Reflect.Str(Reflect.Get(target, "Tier", "Level", "Quality", "Rarity"))
                       ?? Reflect.Str(Reflect.Get(offer, "Tier", "Level", "Quality"));
            var size = Reflect.Str(Reflect.Get(target, "Size", "ItemSize"))
                       ?? Reflect.Str(Reflect.Get(offer, "Size"));
            if (id == null && name == null) return null;
            return new JObject
            {
                ["template_id"] = id, ["name"] = name, ["pos"] = pos,
                ["tier"] = tier, ["size"] = size, ["price"] = price,
                ["section"] = Reflect.Str(Reflect.Get(offer, "Section", "Slot", "Socket")),
            };
        }

        private static string Describe(Type t, int maxMembers)
        {
            var sb = new System.Text.StringBuilder();
            sb.Append("TYPE ").Append(t.FullName).Append("  base=").Append(t.BaseType?.Name).Append('\n');
            try
            {
                foreach (var p in t.GetProperties(BindingFlags.Public | BindingFlags.Instance | BindingFlags.Static)
                               .OrderBy(p => p.Name).Take(maxMembers))
                    sb.Append("  P ").Append(p.PropertyType.Name).Append(' ').Append(p.Name)
                      .Append(p.GetGetMethod()?.IsStatic == true ? " [static]" : "").Append('\n');
                foreach (var f in t.GetFields(BindingFlags.Public | BindingFlags.Instance | BindingFlags.Static)
                               .OrderBy(f => f.Name).Take(maxMembers))
                    sb.Append("  F ").Append(f.FieldType.Name).Append(' ').Append(f.Name)
                      .Append(f.IsStatic ? " [static]" : "").Append('\n');
                foreach (var m in t.GetMethods(BindingFlags.Public | BindingFlags.Instance | BindingFlags.Static)
                               .Where(m => !m.IsSpecialName).OrderBy(m => m.Name).Take(maxMembers))
                    sb.Append("  M ").Append(m.ReturnType.Name).Append(' ').Append(m.Name).Append('\n');
            }
            catch (Exception e) { sb.Append("  <describe failed: ").Append(e.Message).Append(">\n"); }
            return sb.ToString();
        }

        private static Type FindTypeByFullName(string full)
        {
            foreach (var t in GameAssemblies().SelectMany(SafeTypes))
                if (t != null && t.FullName == full) return t;
            return null;
        }

        private static string AccessorsTo(Type target, int limit)
        {
            var sb = new System.Text.StringBuilder();
            int n = 0;
            foreach (var t in GameAssemblies().SelectMany(SafeTypes))
            {
                if (t == null || n >= limit) continue;
                foreach (var f in t.GetFields(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static))
                {
                    if (f.FieldType == target) { sb.Append("  FIELD ").Append(t.FullName).Append('.').Append(f.Name).Append('\n'); n++; if (n >= limit) break; }
                }
                foreach (var p in t.GetProperties(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static))
                {
                    if (p.PropertyType == target) { sb.Append("  PROP  ").Append(t.FullName).Append('.').Append(p.Name).Append('\n'); n++; if (n >= limit) break; }
                }
                foreach (var m in t.GetMethods(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static))
                {
                    if (m.ReturnType == target && m.GetParameters().Length == 0) { sb.Append("  METH  ").Append(t.FullName).Append('.').Append(m.Name).Append("()\n"); n++; if (n >= limit) break; }
                }
            }
            return sb.ToString();
        }

        private static IEnumerable<Type> AllTypes()
        {
            return GameAssemblies().SelectMany(SafeTypes).Where(t => t != null);
        }

        private static Type ByName(string full) => AllTypes().FirstOrDefault(t => t.FullName == full);

        private static string StaticsOf(Type t)
        {
            var sb = new System.Text.StringBuilder();
            try
            {
                foreach (var p in t.GetProperties(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static))
                    sb.Append("    static P ").Append(p.PropertyType.Name).Append(' ').Append(p.Name).Append('\n');
                foreach (var f in t.GetFields(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static))
                    sb.Append("    static F ").Append(f.FieldType.Name).Append(' ').Append(f.Name).Append('\n');
                foreach (var m in t.GetMethods(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static)
                               .Where(m => !m.IsSpecialName))
                    sb.Append("    static M ").Append(m.ReturnType.Name).Append(' ').Append(m.Name)
                      .Append('(').Append(string.Join(", ", m.GetParameters().Select(p => p.ParameterType.Name))).Append(")\n");
            }
            catch (Exception e) { sb.Append("    <err ").Append(e.Message).Append(">\n"); }
            return sb.ToString();
        }

        /// <summary>Probe v4: dump BPP GameInterop state API (the intended mod-facing surface).</summary>
        public string Probe(string outPath)
        {
            var sb = new System.Text.StringBuilder();
            string[] names =
            {
                "BazaarPlusPlus.GameInterop.GameStateProbe",
                "BazaarPlusPlus.Core.GameState.IGameStateProbe",
                "BazaarPlusPlus.Core.GameState.IRunSnapshotProbe",
                "BazaarPlusPlus.Core.GameState.IEncounterStateProbe",
                "BazaarPlusPlus.Core.GameState.RunBasicsSnapshot",
                "BazaarPlusPlus.Core.GameState.PlayerStatsSnapshot",
                "BazaarPlusPlus.Core.GameState.EncounterIdsSnapshot",
                "BazaarPlusPlus.Core.GameState.ChoicePedestalSnapshot",
                "BazaarPlusPlus.Core.GameState.CombatSimSnapshot",
                "BazaarGameShared.Domain.Runs.IRunState",
                "BazaarGameShared.Domain.Entity.EntityManager",
            };
            foreach (var n in names)
            {
                var t = ByName(n);
                sb.AppendLine("=== " + n + " -> " + (t != null ? "FOUND" : "missing") + " ===");
                if (t == null) continue;
                sb.Append(Describe(t, 200));
                sb.Append(StaticsOf(t));
            }

            sb.AppendLine("=== types exposing IGameStateProbe / GameStateProbe statically ===");
            var probeT = ByName("BazaarPlusPlus.Core.GameState.IGameStateProbe");
            var concrete = ByName("BazaarPlusPlus.GameInterop.GameStateProbe");
            foreach (var t in AllTypes())
            {
                foreach (var f in t.GetFields(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static))
                    if (f.FieldType == probeT || f.FieldType == concrete)
                        sb.Append("  FIELD ").Append(t.FullName).Append('.').Append(f.Name).Append('\n');
                foreach (var p in t.GetProperties(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static))
                    if (p.PropertyType == probeT || p.PropertyType == concrete)
                        sb.Append("  PROP  ").Append(t.FullName).Append('.').Append(p.Name).Append('\n');
            }

            sb.AppendLine("=== BPP interop namespaces ===");
            foreach (var ns in AllTypes().Select(t => t.Namespace).Where(n => n != null && n.StartsWith("BazaarPlusPlus.GameInterop")).Distinct())
                sb.Append("  ").Append(ns).Append('\n');

            var text = sb.ToString();
            try { System.IO.File.WriteAllText(outPath, text); } catch (Exception e) { LastError = e.Message; }
            return text;
        }
    }
}
