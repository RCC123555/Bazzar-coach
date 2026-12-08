using System;
using System.Linq;
using Mono.Cecil;

class Program
{
    static void Main(string[] args)
    {
        var asmPath = args[0];
        var mode = args.Length > 1 ? args[1] : "types";   // types | refs
        var filter = args.Length > 2 ? args[2] : "";
        var asm = AssemblyDefinition.ReadAssembly(asmPath);
        var all = asm.MainModule.Types.SelectMany(Flatten).ToList();
        if (mode == "refs")
        {
            foreach (var t in all)
            {
                foreach (var f in t.Fields)
                    if (f.FieldType.Name.Equals(filter, StringComparison.OrdinalIgnoreCase) || f.FieldType.FullName.Contains(filter))
                        Console.WriteLine("F " + t.FullName + "." + f.Name + " : " + f.FieldType.Name + (f.IsStatic ? " [static]" : ""));
                foreach (var p in t.Properties)
                    if (p.PropertyType.FullName.Contains(filter) || p.PropertyType.Name.Equals(filter, StringComparison.OrdinalIgnoreCase))
                        Console.WriteLine("P " + t.FullName + "." + p.Name + " : " + p.PropertyType.Name);
                foreach (var m in t.Methods)
                    if (m.ReturnType.FullName.Contains(filter) || m.ReturnType.Name.Equals(filter, StringComparison.OrdinalIgnoreCase))
                        Console.WriteLine("M " + t.FullName + "." + m.Name + "() : " + m.ReturnType.Name + (m.IsStatic ? " [static]" : ""));
            }
            return;
        }
        foreach (var t in all)
        {
            if (filter.Length > 0 && !t.FullName.Contains(filter, StringComparison.OrdinalIgnoreCase)) continue;
            Console.WriteLine("TYPE " + t.FullName + (t.BaseType != null ? " : " + t.BaseType.Name : ""));
            if (args.Length > 3 && args[3] == "full")
            {
                foreach (var i in t.Interfaces) Console.WriteLine("  I " + i.InterfaceType.Name);
                foreach (var f in t.Fields) Console.WriteLine("  F " + f.FieldType.Name + " " + f.Name + (f.IsStatic ? " [static]" : ""));
                foreach (var p in t.Properties) Console.WriteLine("  P " + p.PropertyType.Name + " " + p.Name);
                foreach (var m in t.Methods.Where(m => !m.IsSpecialName)) Console.WriteLine("  M " + m.ReturnType.Name + " " + m.Name + "(" + string.Join(", ", m.Parameters.Select(x => x.ParameterType.Name)) + ")" + (m.IsStatic ? " [static]" : ""));
            }
        }
    }
    static System.Collections.Generic.IEnumerable<TypeDefinition> Flatten(TypeDefinition t)
    {
        yield return t;
        foreach (var n in t.NestedTypes)
            foreach (var x in Flatten(n)) yield return x;
    }
}
