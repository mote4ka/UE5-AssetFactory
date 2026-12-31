// Instantiated for four coatings and three decal slots by weather_material.py.
// Layer masks use UV0. Only tileable patterns move with the instance's local phase.
float4 gates = float4(CoatZones, saturate((CoatAlpha*255.0-1.0)/254.0));
float4 thickness = float4(ReliefABC,ReliefD.x);
float4 scanHeights = float4(ScanABC,ScanD.x);
float2 scanGradient = 0;
AOOut = Packed.r;
// Choose the closest face for a metric scan. Local Z is up, image V is down.
float3 face = abs(cross(ddx(LocalCM),ddy(LocalCM)));
float2 metric = face.z > max(face.x,face.y) ? float2(LocalCM.x,-LocalCM.y)
              : face.y > face.x ? float2(-LocalCM.x,-LocalCM.z)
              : float2(-LocalCM.y,-LocalCM.z);
// COATING
{
    float3 controls = LayerINDEX;
    float2 sampleUV = BakeUV;
    if (scanHeights[INDEX] > 0) {
        sampleUV = metric / max(.001,float2(controls.x,scanHeights[INDEX])) + phase;
    } else if (controls.x > 0) {
        float3 cm = LocalCM / max(1.0,controls.x);
        sampleUV = float2(cm.x+.73*cm.y,cm.z+.31*cm.y) + phase + float2(.31,.53)*INDEX;
    }
    float2 origin = float2(INDEX%2,INDEX/2)*.5;
    float2 uv = origin + (8.5+frac(sampleUV)*495.0)/1024.0;
    float4 surface = Texture2DSampleGrad(CoatingTex,CoatingTexSampler,uv,
                                       ddx(sampleUV)*.484,ddy(sampleUV)*.484);
    float cover = saturate(gates[INDEX]*CoatINDEX*surface.a);
    color = lerp(color,surface.rgb,cover);
#ifdef BAF_LAYER_PBR
    float3 orm = Texture2DSampleGrad(LayerORMTex,LayerORMTexSampler,uv,
                                    ddx(sampleUV)*.484,ddy(sampleUV)*.484).rgb;
    float2 xy = Texture2DSampleGrad(LayerDetailTex,LayerDetailTexSampler,uv,
                                   ddx(sampleUV)*.484,ddy(sampleUV)*.484).rg;
    xy = (xy*255.0-128.0)/127.0;
    float2 n = xy / max(.2,sqrt(saturate(1.0-dot(xy,xy))));
    // Convert the oriented scan normal into a screen-space height differential (cm).
    // Take derivatives before wrapping the UV or cutting out the frame.
    scanGradient -= cover*float2(dot(n,ddx(metric)),dot(n,ddy(metric)));
    RoughOut = lerp(RoughOut,orm.g*(1-.5*Wetness),cover);
    MetalOut = lerp(MetalOut,orm.b,cover);
    AOOut *= lerp(1.0,orm.r,cover);
#else
    RoughOut = lerp(RoughOut,controls.y*(1-.5*Wetness),cover);
    MetalOut = lerp(MetalOut,controls.z,cover);
#endif
    relief += thickness[INDEX]*.1*cover;
}
// STAMP
{
    // Orientation follows pipeline.decals.project (Blender +Y is UE -Y).
    float3 settings = StampINDEX;
    float plane = settings.x;
    float2 cm = abs(plane)==1 ? float2(-sign(plane)*LocalCM.y,LocalCM.z)
              : abs(plane)==2 ? float2(-sign(plane)*LocalCM.x,LocalCM.z)
              : float2(LocalCM.x,-LocalCM.y);
    float2 relative = cm-float2(MarkINDEXU,MarkINDEXV);
    float sn = sin(MarkINDEXAngle), cs = cos(MarkINDEXAngle);
    float2 st = float2(cs*relative.x+sn*relative.y,sn*relative.x-cs*relative.y)
                / max(float2(MarkINDEXW,MarkINDEXH),.01) + .5;
    float cell = floor(MarkINDEXPick);
    float2 origin = float2(fmod(cell,4),floor(cell*.25))*.25;
    float2 uv = origin+(8.5+saturate(st)*239.0)/1024.0;
    float4 graphic = Texture2DSampleGrad(GraphicTex,GraphicTexSampler,uv,
                                       ddx(st)*.234,ddy(st)*.234);
    float inside = step(max(abs(st.x-.5),abs(st.y-.5)),.5);
    float cover = saturate(inside*Receivers[INDEX]*graphic.a*frac(MarkINDEXPick)*2.0);
    color = lerp(color,graphic.rgb,cover);
#ifdef BAF_DECAL_PBR
    float3 orm = Texture2DSampleGrad(DecalORMTex,DecalORMTexSampler,uv,
                                    ddx(st)*.234,ddy(st)*.234).rgb;
    float2 xy = Texture2DSampleGrad(DecalDetailTex,DecalDetailTexSampler,uv,
                                   ddx(st)*.234,ddy(st)*.234).rg;
    xy = (xy*255.0-128.0)/127.0;
    float2 n = xy / max(.2,sqrt(saturate(1.0-dot(xy,xy))));
    float2 stampCM = st * float2(MarkINDEXW,MarkINDEXH);
    scanGradient -= cover*float2(dot(n,ddx(stampCM)),dot(n,ddy(stampCM)));
    RoughOut = lerp(RoughOut,orm.g*(1-.35*Wetness),cover);
    MetalOut = lerp(MetalOut,orm.b,cover);
    AOOut *= lerp(1.0,orm.r,cover);
#else
    RoughOut = lerp(RoughOut,settings.y*(1-.35*Wetness),cover);
    MetalOut = lerp(MetalOut,0,cover);
#endif
    relief += settings.z*.1*cover;
}
