package s;

#if macro
import haxe.macro.Expr;
import haxe.macro.Context;
#end

typedef ExternType = {
	?name:String,
	?params:Array<ExternType>,
	?fields:Array<ExternVar>
}

typedef ExternTyped = {
	name:String,
	type:ExternType,
}

typedef ExternTypeParam = {
	name:String,
	?defaultType:ExternType,
	?constraints:Array<ExternType>,
	?params:Array<ExternTypeParam>
}

typedef ExternPos = {
	min:Int,
	max:Int,
	file:String
}

typedef ExternMeta = {
	name:String,
	params:Array<String>
}

typedef ExternDef = {
	pos:ExternPos,
	?meta:Array<ExternMeta>
}

typedef ExternField = {
	> ExternTyped,
	> ExternDef,
	?isStatic:Bool
}

typedef ExternVar = {
	> ExternField,
	getter:String,
	setter:String
}

typedef ExternFunc = {
	> ExternField,
	args:Array<ExternFuncArg>,
	?params:Array<ExternTypeParam>,
	?overloads:Array<ExternFunc>
}

typedef ExternFuncArg = {
	> ExternTyped,
	?opt:Bool
}

typedef ExternAlias = {
	> ExternTyped,
	> ExternDef,
	?params:Array<ExternTypeParam>
}

typedef ExternEnum = {
	> ExternAlias,
	> ExternDef,
	vars:Array<ExternVar>
}

typedef ExternNamespace = {
	name:String,
	vars:Array<ExternVar>,
	funcs:Array<ExternFunc>,
	enums:Array<ExternEnum>,
	aliases:Array<ExternAlias>,
	classes:Array<ExternClass>
}

typedef ExternClass = {
	> ExternDef,
	> ExternNamespace,
	?params:Array<ExternTypeParam>,
	?super:ExternType,
	?interfaces:Array<ExternType>,
	?isInterface:Bool
}

typedef ExternModule = {
	> ExternNamespace,
	pack:Array<String>,
	?meta:Array<ExternMeta>,
	?file:String
}

typedef ExternPackage = {
	name:String,
	modules:Array<ExternModule>,
	packages:Array<ExternPackage>
}

typedef ExternModuleInspection = {
	status:String,
	?message:String,
	?modules:Array<ExternModule>
}

class Extern {
	#if macro
	static final externModules:Map<String, Array<ExternModule>> = [];

	public static function onModuleNotFound(callback:String->Array<ExternModule>) {
		static var i = 0;

		Context.onTypeNotFound(type -> {
			var modules = callback(type);
			if (modules == null)
				return null;

			externModules[type] = modules;

			var pos = Context.currentPos();

			return {
				pack: [],
				name: "__load__module__" + i++,
				pos: pos,
				kind: TDClass(),
				isExtern: true,
				meta: [
					{name: ":noCompletion", pos: pos},
					{name: ":dox", params: [macro hide], pos: pos},
					{name: ":build", params: [macro s.Extern.buildExternModule($v{type})], pos: pos}
				],
				fields: []
			};
		});
	}

	static function buildExternModule(module:String):Array<Field> {
		for (module in externModules[module])
			Extern.defineModule(module);
		return [];
	}

	public static function definePackage(pack:ExternPackage) {
		for (m in pack.modules)
			defineModule(m);
		for (p in pack.packages)
			definePackage(p);
	}

	public static function defineModule(module:ExternModule) {
		static var i:Int = 0;

		var modulePos = module.file == null ? Context.currentPos() : Context.makePosition({min: 0, max: 0, file: module.file});
		var moduleTypes:Array<TypeDefinition> = [];

		function defineType(name:String, kind:TypeDefKind, ?meta:Array<ExternMeta>, ?params:Array<ExternTypeParam>, ?fields:Array<Field>, ?pos:ExternPos) {
			var typePos = pos == null ? modulePos : Context.makePosition(pos);
			moduleTypes.push({
				pack: module.pack,
				pos: typePos,
				isExtern: true,
				name: name,
				kind: kind,
				meta: getMetadata(meta, typePos),
				params: getTypeParamDecls(params),
				fields: fields ?? []
			});
		}

		function defineFieldType(field:ExternField, kind:FieldType, ?access:Array<Access>)
			defineType(field.name, TDField(kind, (access ?? []).concat(field.isStatic == true ? [APublic, AStatic] : [APublic])), field.meta, field.pos);

		function defineEnumType(e:ExternEnum)
			defineType(e.name, TDAbstract(getComplexType(e.type), [AbEnum]), e.meta, e.params, e.vars.map(v -> getVarField(v)), e.pos);

		function defineClassType(c:ExternClass) {
			var fields = [];

			// class vars
			for (v in c.vars)
				fields.push(getVarField(v));

			// class funcs
			for (f in c.funcs)
				for (ff in getFunctionFields(f))
					fields.push(ff);

			// class nested enums
			for (e in c.enums) {
				e.name = c.name + "_" + e.name;
				defineEnumType(e);
			}

			// class nested aliases
			for (a in c.aliases) {
				a.name = c.name + "_" + a.name;
				defineType(a.name, TDAlias(getComplexType(a.type)), a.meta, a.params);
			}

			// class nested classes
			for (n in c.classes) {
				n.name = c.name + "_" + n.name;
				defineClassType(n);
			}

			var k = TDClass(getTypePath(c.super), c.interfaces?.map(type -> getTypePath(type)), c.isInterface == true);
			defineType(c.name, k, c.meta, c.params, fields, c.pos);
		}

		// module-level fields
		if (module.vars.length + module.funcs.length > 0) {
			var moduleLevelName = "$fields" + i++;

			// module-level vars
			for (v in module.vars) {
				v.isStatic = true;

				defineFieldType(v, FProp(v.getter, v.setter, getComplexType(v.type)));
			}

			// module-level funcs
			for (f in module.funcs) {
				f.isStatic = true;

				var name = f.name;
				var fun = getFunction(f);
				var access = [AInline];
				fun.expr = macro return $i{moduleLevelName}.$name($a{f.args.map(a -> macro $i{a.name})});

				defineFieldType(f, FFun(fun), access);

				if (f.overloads?.length > 0) {
					access.push(AOverload);

					for (o in f.overloads) {
						o.isStatic = true;

						var name = o.name;
						var fun = getFunction(o);
						fun.expr = macro return $i{moduleLevelName}.$name($a{o.args.map(a -> macro $i{a.name})});

						defineFieldType(o, FFun(fun), [AInline, AOverload]);
					}
				}
			}

			// TODO: make private
			module.classes.push({
				pos: {min: 0, max: 0, file: module.file},
				meta: module.meta,
				name: moduleLevelName,
				vars: module.vars,
				funcs: module.funcs,
				enums: [],
				aliases: [],
				classes: []
			});
		}

		// enums
		for (e in module.enums)
			defineEnumType(e);

		// aliases
		for (a in module.aliases)
			defineType(a.name, TDAlias(getComplexType(a.type)), a.meta, a.params, a.pos);

		// classes
		for (c in module.classes)
			defineClassType(c);

		Context.defineModule(module.pack.concat([module.name]).join("."), moduleTypes);
	}

	public static function getMetadata(meta:Array<ExternMeta>, pos:Position):Metadata
		return meta?.map(m -> {name: m.name, params: m.params.map(p -> Context.parseInlineString(p, pos)), pos: pos});

	public static function getVarField(v:ExternVar):Field {
		return {
			name: v.name,
			pos: Context.makePosition(v.pos),
			kind: FProp(v.getter, v.setter, getComplexType(v.type)),
			access: v.isStatic == true ? [APublic, AStatic] : [APublic],
			meta: [],
			doc: "",
		}
	}

	public static function getFunctionField(f:ExternFunc):Field
		return {
			name: f.name,
			pos: Context.makePosition(f.pos),
			kind: FFun(getFunction(f)),
			access: f.isStatic == true ? [APublic, AStatic] : [APublic],
			meta: [],
			doc: "",
		}

	public static function getFunctionFields(f:ExternFunc):Array<Field> {
		var fields = [];

		var fun = getFunctionField(f);
		fields.push(fun);

		if (f.overloads?.length > 0) {
			fun.access.push(AOverload);

			for (o in f.overloads) {
				var ofun = getFunctionField(o);
				ofun.access.push(AOverload);
				fields.push(ofun);
			}
		}

		return fields;
	}

	public static function getFunction(f:ExternFunc):Function
		return {
			ret: getComplexType(f.type),
			args: getFunctionArgs(f.args),
			params: getTypeParamDecls(f.params)
		}

	public static function getFunctionArg(arg:ExternFuncArg):FunctionArg
		return {
			name: arg.name,
			opt: arg.opt,
			type: getComplexType(arg.type)
		}

	public static function getFunctionArgs(args:Array<ExternFuncArg>):Array<FunctionArg>
		return args.map(getFunctionArg);

	public static function getTypeParamDecl(tp:ExternTypeParam):TypeParamDecl
		return {
			name: tp.name,
			defaultType: getComplexType(tp.defaultType),
			params: tp.params?.map(getTypeParamDecl),
			constraints: tp.constraints?.map(getComplexType)
		}

	public static function getTypeParamDecls(tp:Array<ExternTypeParam>):Array<TypeParamDecl>
		return tp?.map(getTypeParamDecl);

	public static function getTypePath(type:ExternType):TypePath {
		if (type?.name == null)
			return null;

		var name = type.name;

		var t = name.split(".");
		var n = t.length - 1;
		var params = type.params?.map(p -> TPType(getComplexType(p)));

		if (n > 0) {
			var c = t[n - 1].charAt(0);
			if (c == c.toUpperCase())
				return {
					pack: t.slice(0, --n),
					name: t[n],
					sub: t[n + 1],
					params: params
				}
		}

		return {pack: t.slice(0, n), name: t[n], params: params}
	}

	public static function getComplexType(type:ExternType):ComplexType {
		if (type == null)
			return null;

		if (type.fields != null) {
			var anon = TAnonymous(type.fields.map(getVarField));
			return type.name == null ? anon : TNamed(type.name, anon);
		}

		return TPath(getTypePath(type));
	}
	#end
}
