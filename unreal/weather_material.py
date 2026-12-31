"""UE Editor helpers. All writes are confined to the private P4 content directory."""
from pathlib import Path
import unreal as ue

FOLDER = "/Game/BAF_P4"
edit = ue.MaterialEditingLibrary
assets = ue.EditorAssetLibrary
tools = ue.AssetToolsHelpers.get_asset_tools()
sampler = ue.MaterialSamplerType
settings = ue.TextureCompressionSettings
COLOR_MAPS = {"BC","LayerAtlas","DecalAtlas"}
EXTRA = ("LayerMasks","LayerAtlas","Receivers","DecalAtlas")
CONTROLS = ("Layer0","Layer1","Layer2","Layer3","ReliefABC","ReliefD","Stamp0","Stamp1","Stamp2","ScanABC","ScanD")
PBR = ("LayerDetail","LayerORM","DecalDetail","DecalORM")


def is_normal(tag):
    return tag in ("N","LayerDetail","DecalDetail")


def prop(obj, **fields):
    for key,value in fields.items():
        obj.set_editor_property(key,value)
    return obj


def create(name, cls, factory):
    obj = tools.create_asset(name, FOLDER, cls, factory())
    if not obj:
        raise RuntimeError(f"Cannot create {name}")
    return obj


def save(obj):
    if (not obj.get_path_name().startswith(FOLDER+"/")
            or not assets.save_loaded_asset(obj,only_if_is_dirty=False)):
        raise RuntimeError(f"Cannot save {obj}")
    return obj


def texture(folder, info, tag):
    source = folder/info["file"]
    if source.parent!=folder or source.suffix!=".png":
        raise ValueError(source)
    task = prop(ue.AssetImportTask(),filename=str(source),destination_path=FOLDER,
                destination_name=source.stem,automated=True,save=False,replace_existing=False)
    tools.import_asset_tasks([task])
    tex, = task.get_objects()
    if not isinstance(tex,ue.Texture2D) or tex.get_name()!=source.stem:
        raise RuntimeError(f"Unexpected texture {tex}")
    kind = (settings.TC_DEFAULT if tag in COLOR_MAPS else
            settings.TC_NORMALMAP if is_normal(tag) else settings.TC_MASKS)
    prop(tex,compression_settings=kind,srgb=tag in COLOR_MAPS,flip_green_channel=False)
    save(tex)
    if (tex.get_editor_property("compression_settings")!=kind or tex.get_editor_property("srgb")!=(tag in COLOR_MAPS)
            or tex.blueprint_get_size_x()!=info["size"] or tex.blueprint_get_size_y()!=info["size"]):
        raise RuntimeError(f"Invalid texture settings: {source}")
    return tex


def variant_code(code,roles):
    # The only substitutions are static slot numbers. No content from JSON is executed.
    text = Path(__file__).with_name("variants.hlsl").read_text("utf-8")
    setup,body = text.split("// COATING")
    layer,stamp = body.split("// STAMP")
    extra = setup+"".join(layer.replace("INDEX",str(i)) for i in range(4))
    extra += "".join(stamp.replace("INDEX",str(i)) for i in range(3))
    anchor = "float2 ux = ddx(BakeUV)"
    if code.count(anchor)!=1:
        raise ValueError("Missing surface stage")
    gradient = "float hx = ddx(relief), hy = ddy(relief);"
    if code.count(gradient)!=1:
        raise ValueError("Missing surface gradient")
    defines = "".join("#define BAF_"+k.upper()+"_PBR 1\n" for k in roles)
    clear = "".join("#undef BAF_"+k.upper()+"_PBR\n" for k in roles)
    code = code.replace(anchor,defines+extra+"\n"+clear+anchor)
    return code.replace(gradient,gradient+"\nhx += scanGradient.x; hy += scanGradient.y;")


def master(textures, channels, diagnostic=False, variants=False):
    name = "M_WeatheringMaskCheck" if diagnostic else "M_Weathering"
    roles = tuple(k for k in ("Layer","Decal") if k+"ORM" in textures)
    variant_name = "M_Variants"+"".join("_"+k for k in roles)
    mat = create(variant_name if variants else name,ue.Material,ue.MaterialFactoryNew)
    code = Path(__file__).with_name("weathering.hlsl").read_text("utf-8")
    if variants:
        code = variant_code(code,roles)
    if diagnostic:
        prop(mat,shading_model=ue.MaterialShadingModel.MSM_UNLIT)
        code = "#define BAF_P4_MASK_VIEW 1\n" + code
    def node(cls,x,y,**values):
        return prop(edit.create_material_expression(mat,cls,x,y),**values)

    sources = {}
    tags = ("BC","N","ORM","Wear","Noise")+(EXTRA if variants else ())
    tags += tuple(k for k in PBR if k in textures)
    for i,tag in enumerate(tags):
        obj = tag in ("Noise","LayerAtlas","DecalAtlas") or tag in PBR
        cls = ue.MaterialExpressionTextureObjectParameter if obj else ue.MaterialExpressionTextureSampleParameter2D
        kind = (sampler.SAMPLERTYPE_COLOR if tag in COLOR_MAPS else
                sampler.SAMPLERTYPE_NORMAL if is_normal(tag) else sampler.SAMPLERTYPE_MASKS)
        sources[tag] = node(cls,-1500,i*320,parameter_name="P4_"+tag,texture=textures[tag],sampler_type=kind)
    transform = ue.MaterialPositionTransformSource
    world = node(ue.MaterialExpressionWorldPosition,-1830,-540)
    local = node(ue.MaterialExpressionTransformPosition,-1400,-540,
                 transform_source_type=transform.TRANSFORMPOSSOURCE_WORLD,
                 transform_type=transform.TRANSFORMPOSSOURCE_LOCAL)
    if not edit.connect_material_expressions(world,"",local,""):
        raise RuntimeError("Missing world to local transform")
    links = {"LocalCM":(local,""),"BakeUV":(node(ue.MaterialExpressionTextureCoordinate,-1400,-295),""),
             "SurfaceRGB":(sources["BC"],"RGB"),"BaseN":(sources["N"],"RGB"),
             "Packed":(sources["ORM"],"RGB"),"Zones":(sources["Wear"],"RGB"),
             "Susceptibility":(sources["Wear"],"A"),"GrainTex":(sources["Noise"],"")}
    if variants:
        links.update(CoatZones=(sources["LayerMasks"],"RGB"),CoatAlpha=(sources["LayerMasks"],"A"),
                     Receivers=(sources["Receivers"],"RGB"),CoatingTex=(sources["LayerAtlas"],""),
                     GraphicTex=(sources["DecalAtlas"],""))
        for tag in PBR:
            if tag in sources:
                links[tag+"Tex"] = (sources[tag],"")
        for i,name in enumerate(CONTROLS):
            links[name] = (node(ue.MaterialExpressionVectorParameter,-950,5250+i*160,
                                parameter_name=name,default_value=ue.LinearColor(0,0,0,1)),"")
    for i,name in enumerate(channels):
        links[name] = (node(ue.MaterialExpressionScalarParameter,-950,-210+i*155,parameter_name=name,
                            default_value=1. if name=="TileScale" else .0,
                            use_custom_primitive_data=True,primitive_data_index=i),"")
    after = max(1080,len(channels)*155)
    links["Pigment"] = (node(ue.MaterialExpressionVectorParameter,-950,after,
                             parameter_name="Pigment",default_value=ue.LinearColor(1,1,1,1)),"")
    for i,name in enumerate(("SteelBody","RoughScale")):
        links[name] = (node(ue.MaterialExpressionScalarParameter,-950,after+160+i*160,
                            parameter_name=name,default_value=1.),"")
    types = ue.CustomMaterialOutputType
    outputs = [prop(ue.CustomOutput(),output_name=name,output_type=kind)
               for name,kind in (("RoughOut",types.CMOT_FLOAT1),("MetalOut",types.CMOT_FLOAT1),
                                 ("NormalOut",types.CMOT_FLOAT3))]
    if variants:
        outputs.append(prop(ue.CustomOutput(),output_name="AOOut",output_type=types.CMOT_FLOAT1))
    shader = node(ue.MaterialExpressionCustom,-440,0,description="P4 | Local surface weathering",
                  inputs=[prop(ue.CustomInput(),input_name=k) for k in links],
                  additional_outputs=outputs,output_type=types.CMOT_FLOAT3,
                  code=code)
    for name,(expression,channel) in links.items():
        if not edit.connect_material_expressions(expression,channel,shader,name):
            raise RuntimeError(f"Missing material input {name}")
    mp = ue.MaterialProperty
    if diagnostic:
        if not edit.connect_material_property(shader,"",mp.MP_EMISSIVE_COLOR):
            raise RuntimeError("Missing mask output")
        edit.recompile_material(mat)
        return mat  # Temporary diagnostic, never used in the saved map.
    for expr,channel,key in [(shader,"",mp.MP_BASE_COLOR),(shader,"RoughOut",mp.MP_ROUGHNESS),
                             (shader,"MetalOut",mp.MP_METALLIC),(shader,"NormalOut",mp.MP_NORMAL),
                             (shader if variants else sources["ORM"],"AOOut" if variants else "R",
                              mp.MP_AMBIENT_OCCLUSION)]:
        if not edit.connect_material_property(expr,channel,key):
            raise RuntimeError(f"Missing material output {key}")
    edit.recompile_material(mat)
    return save(mat)


def instance(row, parent, textures):
    mi = create("MI_"+row["id"],ue.MaterialInstanceConstant,ue.MaterialInstanceConstantFactoryNew)
    edit.set_material_instance_parent(mi,parent)
    for tag,tex in textures.items():
        edit.set_material_instance_texture_parameter_value(mi,"P4_"+tag,tex)
    edit.set_material_instance_scalar_parameter_value(mi,"SteelBody",float(row["profile"]=="container"))
    edit.set_material_instance_scalar_parameter_value(mi,"RoughScale",row["roughness"])
    edit.set_material_instance_vector_parameter_value(mi,"Pigment",ue.LinearColor(*row["tint"],1))
    for name,value in row.get("vectors",{}).items():
        edit.set_material_instance_vector_parameter_value(mi,name,ue.LinearColor(*value,1))
    edit.update_material_instance(mi)
    save(mi)
    for tag,tex in textures.items():
        if edit.get_material_instance_texture_parameter_value(mi,"P4_"+tag)!=tex:
            raise RuntimeError(f"Invalid material binding: {tag}")
    return mi
