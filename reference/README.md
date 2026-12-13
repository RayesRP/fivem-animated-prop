# Reference XML — known-good formats

These files came from props that **animate on a live FiveM server**. Use them to
check the format of anything this skill produces. They are trimmed for size; the
structure and attribute names are exact.

| file | what it proves |
|---|---|
| `working.ytyp.xml` | archetype produced by this skill — `rys_mermaid`, flags 524800 |
| `alien_fish.ytyp.xml` | server-verified archetype — `rz_alien_fish`, flags 524928 |
| `working.ydr.head.xml` | drawable head: bounds, texture dictionary, shaders, first bones |
| `working.ydr.geometry.xml` | drawable geometry: vertex layout with `Colour0` |
| `working.ycd.xml` | clip dictionary: clip, animation, bone ids, sequence shape |

## ytyp

Both files are authoritative. Compare a newly built one against
`working.ytyp.xml`.

```
<CMapTypes>
 <extensions />
 <archetypes>
  <Item type="CBaseArchetypeDef">
   <lodDist value="200" />
   <flags value="524800" />            <- 524800 works; 524928 also works (adds flag8)
   <specialAttribute value="0" />
   <bbMin .../> <bbMax .../> <bsCentre .../> <bsRadius .../>
   <hdTextureDist value="100" />
   <name>...</name>
   <textureDictionary>...</textureDictionary>
   <clipDictionary>...</clipDictionary>
   <drawableDictionary />
   <physicsDictionary />
   <assetType>ASSET_TYPE_DRAWABLE</assetType>
   <assetName>...</assetName>
   <extensions />
  </Item>
 </archetypes>
 <name>...</name>
 <dependencies />
 <compositeEntityTypes itemType="CCompositeEntityType" />
</CMapTypes>
```

Notes:

- `<name>`, `<textureDictionary>`, `<assetName>` all hold the **same** value.
- `<clipDictionary>` holds `clip@<prop>`. CodeWalker renders it as
  `hash_XXXXXXXX` when the string is not in its name table — that is normal, not
  a defect. Resolve it with `jenk("clip@<prop>")` to confirm.
- `<drawableDictionary />` and `<physicsDictionary />` are empty elements. They
  must be present even when empty.
- `flags` values seen in the wild on working props: `0`, `32`, `524800`,
  `524928`, `537395712`. For an animated prop use 524800.

## ydr head

```
<Drawable>
 <Name>rys_mermaid</Name>
 <BoundingSphereCenter ... /> <BoundingSphereRadius ... />
 <BoundingBoxMin ... /> <BoundingBoxMax ... />
 <LodDistHigh value="9998" /> ... <LodDistVlow value="9998" />
 <FlagsHigh value="1" /> <FlagsMed value="0" /> ...
 <ShaderGroup>
  <TextureDictionary>
   <Item>
    <Name>Mermaid_lp_Corpo_mat_lp_BaseColor</Name>
    <Width value="512" /> <Height value="512" />
    <MipLevels value="1" />
    <Format>D3DFMT_DXT5</Format>
    <FileName>Mermaid_lp_Corpo_mat_lp_BaseColor.dds</FileName>
   </Item>
   <!-- one <Item> per embedded texture -->
  </TextureDictionary>
  <Shaders>
   <Item>
    <Name>hash_8F245469</Name>
    <FileName>hash_9D183303</FileName>     <- jenk("emissive.sps")
    <RenderBucket value="0" />
    <Parameters>
     <Item name="DiffuseSampler" type="Texture">
      <Name>Mermaid_lp_Corpo_mat_lp_BaseColor</Name>
     </Item>
    </Parameters>
   </Item>
  </Shaders>
 </ShaderGroup>
 <Skeleton>
  <Bones>
   <Item>
    <Name>Creatura_riggata:joint_busto_02</Name>
    <Tag value="0" />
    <Index value="0" />
    <ParentIndex value="-1" />
    <SiblingIndex value="-1" />
    <Flags>RotX, RotY, RotZ, Unk0</Flags>
    <Translation x="0" y="0" z="0" />
    <Rotation x="..." y="..." z="..." w="..." />
    <Scale x="1" y="1" z="1" />
   </Item>
   <!-- one <Item> per bone -->
  </Bones>
 </Skeleton>
 <DrawableModelsHigh> ... </DrawableModelsHigh>
</Drawable>
```

Notes:

- `MipLevels value="1"` and `Format D3DFMT_DXT5`. A value of `D3DFMT_DXT1` with
  `MipLevels value="0"` means the file has not been through CodeWalker yet — the
  XML path writes placeholders and CodeWalker fills them in from the DDS.
- Root bone has `Tag value="0"` and `ParentIndex value="-1"`.
- Shaders are written as `hash_XXXXXXXX` rather than `emissive.sps`; both are
  valid. Confirm with `jenk("emissive.sps") == 0x9D183303`.

## ydr geometry

Shows the vertex layout. `Colour0` must be present, and every vertex's four
colour components must be `255 255 255 255`.

```
<VertexBuffer>
 <Flags value="0" />
 <Layout type="GTAV1">
  <Position /> <BlendWeights /> <BlendIndices />
  <Normal /> <Colour0 /> <TexCoord0 />
 </Layout>
 <Data>
  <!--
   20 whitespace-separated numbers per vertex, in layout order:
     Position     3
     BlendWeights 4
     BlendIndices 4
     Normal       3
     Colour0      4   <- must be 255 255 255 255
     TexCoord0    2
  -->
 </Data>
</VertexBuffer>
```

## ycd

```
<ClipDictionary>
  <Clips>
    <Item>
      <Hash>rys_mermaid</Hash>              <- equals the DRAWABLE name
      <Name>pack:/rys_mermaid</Name>        <- no ".clip" suffix
      <Type value="Animation" />
      <Unknown30 value="0" />
      <AnimationHash>rys_mermaid</AnimationHash>
      <StartTime value="0" />
      <EndTime value="3.3333333" />
      <Rate value="1.0" />
    </Item>
  </Clips>
  <Animations>
    <Item>
      <Hash>rys_mermaid</Hash>
      <Unknown10 value="0" />
      <FrameCount value="101" />              <- frames 0..100 at 30 fps
      <SequenceFrameLimit value="131" />      <- FrameCount + 30
      <Duration value="3.3333333" />          <- 100 / 30
      <Unknown1C>hash_1286F7C7</Unknown1C>
      <BoneIds>
        <Item>
          <BoneId value="6505" />              <- bone TAG, not bone index
          <Track value="0" />                  <- 0 = BonePosition (Vector3)
          <Unk0 value="0" />                   <- format: 0 = Vector3
        </Item>
        <Item>
          <BoneId value="0" />                 <- tag 0 = root bone
          <Track value="1" />                  <- 1 = BoneRotation (Quaternion)
          <Unk0 value="1" />                   <- format: 1 = Quaternion
        </Item>
      </BoneIds>
      <Sequences>
        <Item>
          <Hash>hash_00000000</Hash>
          <FrameCount value="101" />
          <SequenceData>
           <Item>
            <Channels>
             <Item>
              <Type value="QuantizeFloat" />
              <Quantum value="0.0054781437" />
              <Offset value="0" />
              <Values><!-- one float per frame --></Values>
             </Item>
            </Channels>
           </Item>
          </SequenceData>
        </Item>
      </Sequences>
    </Item>
  </Animations>
</ClipDictionary>
```

Notes:

- `Track` and `Unk0` always agree: `0`/`0` for position, `1`/`1` for rotation.
  Never `2` (BoneScale) — scale channels crash CodeWalker.
- `BoneId` is the bone **tag** from the ydr skeleton, not its array index.
  Confirmed by Sollumz `build_name_bone_map()`, which maps name to
  `bone_properties.tag`.
- `Duration = FrameCount_end / fps`, i.e. `(frames - 1) / fps`. 101 frames at
  30 fps = 3.3333 s.
- Only bones that actually move need a BoneId entry. A working 25-bone prop
  ships 15; a working 114-bone prop ships 176. Both extremes are fine.
- `SequenceFrameLimit` is `FrameCount + 30` in every observed file.

## Resolving a hash back to a name

```python
import CodeWalker.GameFiles as GF
GF.JenkHash.GenHash("emissive.sps")            # 0x9D183303  -> 2635596547
GF.JenkHash.GenHash("normal_spec.sps")         # 0x14A780FD
GF.JenkHash.GenHash("clip@rz_alien_fish")      # 0x1839F743  -> matches its ytyp
```

Common shader hashes:

| file | hash | decimal |
|---|---|---|
| `default.sps` | `0x18AD1594` | 413996436 |
| `emissive.sps` | `0x9D183303` | 2635596547 |
| `normal.sps` | `0xAFBD2C9D` | 2948410525 |
| `normal_spec.sps` | `0x14A780FD` | 346521853 |
| `normal_spec_emissive.sps` | `0x4F729794` | 1332656020 |
