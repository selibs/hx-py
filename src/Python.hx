package;

#if macro
import sys.FileSystem;
import sys.io.Process;
import haxe.Json;
import haxe.io.Path;
import haxe.macro.Context;
import s.Extern;
#end

class Python {
	#if macro
	static var process:Process;
	static var typePaths:Map<String, String> = [];

	public static function use(paths:Array<String>) {
		process = new Process("python", ["tools/python/inspector.py"]);
		typePaths.clear();

		for (path in paths)
			setPath(path, []);

		Extern.onModuleNotFound(inspectModule);
		Context.onAfterGenerate(process.close);
	}

	static function setPath(path:String, pack:Array<String>) {
		if (!FileSystem.exists(path))
			Context.error(path + " does not exist!", Context.currentPos());

		var name = Path.withoutDirectory(Path.withoutExtension(path));

		if (FileSystem.isDirectory(path)) {
			var modulePack = pack.concat([name]);
			for (file in FileSystem.readDirectory(path))
				setPath(Path.join([path, file]), modulePack);
		} else if (Path.extension(path) == "py") {
			if (name == "__init__") {
				var n = pack.length - 1;
				name = pack[n];
				pack = pack.slice(0, n);
			}

			var module = pack.concat([sanitize(name)]).join(".");
			typePaths[module] = path;
		}
	}

	static function inspectModule(module:String):Array<ExternModule> {
		var path = typePaths[module];
		if (path == null)
			return null;

		process.stdin.writeString(path + "\n");
		process.stdin.flush();

		var out = process.stdout.readLine().toString();

		if (out.length <= 0)
			Context.error("Failed to inspect module " + path, Context.currentPos());

		var inspection:ExternModuleInspection = Json.parse(out);
		if (inspection.status != "ok")
			Context.error(inspection.message, Context.currentPos());

		return inspection.modules;
	}

	static function sanitize(name:String):String {
		if (name.charAt(0) == "_")
			name = "p" + name;
		name = name.charAt(0).toUpperCase() + name.substr(1);
		return name;
	}
	#end
}
