// Instantiated for four coatings and three decal slots by weather_material.py.
// Layer masks use UV0. Only tileable patterns move with the instance's local phase.
float4 gates = float4(CoatZones, saturate((CoatAlpha*255.0-1.0)/254.0));
float4 thickness = float4(ReliefABC,ReliefD.x);
// COATING
{
    float3 controls = LayerINDEX;
    float2 sampleUV = BakeUV;
    if (controls.x > 0) {
        float3 cm = LocalCM / max(1.0,controls.x);
        sampleUV = float2(cm.x+.73*cm.y,cm.z+.31*cm.y) + phase + float2(.31,.53)*INDEX;
    }
    float2 origin = float2(INDEX%2,INDEX/2)*.5;
    float2 uv = origin + (8.5+frac(sampleUV)*495.0)/1024.0;
    float4 surface = Texture2DSampleGrad(CoatingTex,CoatingTexSampler,uv,
                                       ddx(sampleUV)*.484,ddy(sampleUV)*.484);
    float cover = saturate(gates[INDEX]*CoatINDEX*surface.a);
    color = lerp(color,surface.rgb,cover);
    RoughOut = lerp(RoughOut,controls.y*(1-.5*Wetness),cover);
    MetalOut = lerp(MetalOut,controls.z,cover);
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
    RoughOut = lerp(RoughOut,settings.y*(1-.35*Wetness),cover);
    MetalOut = lerp(MetalOut,0,cover);
    relief += settings.z*.1*cover;
}
