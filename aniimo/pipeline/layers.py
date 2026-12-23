"""Export referenced Texture2DArray and Cubemap base-level slices."""

from UnityPy.enums.GraphicsFormat import GRAPHICS_TO_TEXTURE_MAP, GraphicsFormat
from UnityPy.export.Texture2DConverter import parse_image_data
from UnityPy.helpers.ResourceReader import get_resource_data

from .io_utils import atomic_path, clean
from .recover_hdr import save_rgba_half


def save_texture(root, stem, obj):
    texture = obj.read()
    if texture.m_TextureFormat == 17:  # RGBAHalf: UnityPy's PNG path loses HDR/alpha.
        location = f"Textures/{stem}.exr"
        save_rgba_half(root / location, texture.get_image_data(), texture.m_Width, texture.m_Height)
    else:
        location = f"Textures/{stem}.png"
        with atomic_path(root / location) as tmp:
            texture.image.save(tmp, format="PNG", compress_level=1)
    return location, [texture.m_Width, texture.m_Height]


def save_layers(root, obj):
    texture = obj.read()
    cube = obj.type.name == "Cubemap"
    count = 6 if cube else texture.m_Depth
    fmt = texture.m_TextureFormat if cube else GRAPHICS_TO_TEXTURE_MAP[GraphicsFormat(texture.m_Format)]
    data = texture.image_data
    if not data:
        stream = texture.m_StreamData
        data = get_resource_data(stream.path, obj.assets_file, stream.offset, stream.size)
    if count <= 0 or not data or len(data) % count:
        raise ValueError(f"Cannot split {len(data)} texture bytes into {count} layers")
    stride = len(data) // count
    cab = clean(obj.assets_file.name)
    name = clean(texture.m_Name)
    folder = f"Textures/Arrays/{name}__{cab[4:12]}_{obj.path_id}"
    paths = []
    for index in range(count):
        raw = data[index * stride:(index + 1) * stride]
        if fmt == 17:
            path = f"{folder}/{index:02d}.exr"
            save_rgba_half(root / path, raw, texture.m_Width, texture.m_Height)
        else:
            path = f"{folder}/{index:02d}.png"
            image = parse_image_data(raw, texture.m_Width, texture.m_Height, fmt, obj.version, 0)
            with atomic_path(root / path) as tmp:
                image.save(tmp, format="PNG", compress_level=1)
        paths.append(path)
    return [obj.type.name, texture.m_Name, paths]
