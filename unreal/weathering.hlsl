// UV0 is always fixed. Only the continuous, tileable noise field moves.
// Two skewed local projections keep detail on all six sides and across UV seams.
float3 p4 = LocalCM * (0.01 * TileScale);
float2 phase = float2(ShiftU, ShiftV);
float2 a = float2(p4.x + .73*p4.y, p4.z + .16*p4.y) + phase;
float2 b = float2(p4.y - .51*p4.x, p4.z - .68*p4.x + .21*p4.y) - phase.yx;
float3 coarse = Texture2DSample(GrainTex, GrainTexSampler, a).rgb;
float3 fine = Texture2DSample(GrainTex, GrainTexSampler, b * 2.71).rgb;
float noise = .45*coarse.r + .22*fine.r + .18*coarse.b + .15*fine.b;
float runs = smoothstep(.47, .83, .8*coarse.g + .2*fine.g);
float edge = saturate((Susceptibility*255.0 - 1.0)/254.0);
float risk = noise + .23*edge + .14*Zones.r + .09*Zones.b + .07*runs;
// Painted steel and the bare lifting eyes on concrete are the only ferrous parts.
float corrodible = max(SteelBody, step(.5, Packed.b));
float oxide = smoothstep(.96 - .42*RustAmount, 1.04 - .42*RustAmount, risk)
              * smoothstep(0, .14, RustAmount) * corrodible;
float scraped = smoothstep(.55, .91, edge*Abrasion + .46*fine.b)
                * smoothstep(.52,.75,coarse.b) * SteelBody;
float dirt = saturate(DirtAmount * (.90*Zones.r + .59*Zones.b + .25*Zones.g)
                      * smoothstep(.22,.75,noise) * 1.8);
float dust = saturate(.62 * DirtAmount * Zones.g * fine.r);
float wear = saturate(edge * Abrasion * smoothstep(.46,.79,noise));
float3 color = SurfaceRGB * Pigment * (1.0 + Fade*(.28+coarse.r*.38));
color = lerp(color, float3(.46,.39,.28), wear*.42);
// Dark undercut around the peeled paint, brighter powder on fresh oxide.
float crust = saturate(.20 + 1.65*(fine.b-.32) + .4*(coarse.r-.5));
float3 oxideRGB = lerp(float3(.089,.021,.009),float3(.366,.097,.029),crust);
color *= 1.0 - .24*runs*corrodible*RustAmount*(.3+edge);
color = lerp(color, oxideRGB*(.62+.64*coarse.b), oxide);
color *= 1.0 - .33*4.0*oxide*(1.0-oxide);
color = lerp(color, float3(.41,.44,.43), scraped);
color = lerp(color, float3(.155,.082,.038)*(.49+fine.r), dirt);
color = lerp(color, float3(.50,.40,.27), dust);
float rough = lerp(saturate(Packed.g*RoughScale - .18*wear), .72+.22*fine.b, oxide);
rough = lerp(rough, .24+.14*fine.b, scraped);
RoughOut = clamp(lerp(rough,.91,saturate(dirt+dust))*(1-.72*Wetness), .10, 1.0);
MetalOut = step(.5,max(Packed.b*(1-oxide),scraped)) * (1-step(.35,dirt+dust));

// Convert the small height change (cm) into a slope along the baked tangent axes.
float relief = .027*dirt + .038*oxide*(fine.b-.72) - .055*scraped;
float2 ux = ddx(BakeUV), uy = ddy(BakeUV);
float3 px = ddx(LocalCM), py = ddy(LocalCM);
float hx = ddx(relief), hy = ddy(relief);
float2 slope = float2(hx*uy.y-hy*ux.y,hy*ux.x-hx*uy.x);
slope *= sign(ux.x*uy.y-ux.y*uy.x);
slope /= max(1e-8, float2(length(px*uy.y-py*ux.y),length(py*ux.x-px*uy.x)));
NormalOut = normalize(float3(BaseN.xy-clamp(slope,-.42,.42),max(.01,BaseN.z)));
#ifdef BAF_P4_MASK_VIEW
// Diagnostic material only, compiled after profiling. Count visible rust after top coats.
float visibleRust = oxide*(1-scraped)*(1-dirt)*(1-dust);
return visibleRust >= .5 ? float3(1,0,0) : float3(0,1,0);
#undef BAF_P4_MASK_VIEW
#else
return saturate(color*(1-.32*Wetness));
#endif
