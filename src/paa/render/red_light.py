"""Make a red-on-black screen edition from the vector Atlas PDF."""

from pathlib import Path
from tempfile import TemporaryDirectory

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, ContentStream, FloatObject, NameObject


def red_level(rgb):
    """Map the Atlas print palette to screen brightness."""
    r, g, b = (round(float(v) * 255) for v in rgb)
    if (r, g, b) == (82, 103, 75):  # Galactic Centre windows below excellent
        return 190
    if r >= 250:  # paper, chart background and label halos
        return 0
    if r >= 234:  # table headings
        return 18
    if r >= 170:  # pale rules
        return 105
    if r == 156 and g == 153:  # chart grid
        return 115
    if r == 119 and g == 115:
        return 166
    if r == 85 and g == 82:
        return 245
    return 255


def recolour(stream, *, cover=False):
    operations = stream.operations
    colours = [(args, op) for args, op in operations if op in (b"rg", b"RG")]
    if cover:
        # The cover ends with the QR background and modules. Keep positive polarity.
        if [list(a) for a, _ in colours[-2:]] != [[1, 1, 1], [0, 0, 0]]:
            raise ValueError("Unexpected Atlas QR colours")
        colours[-2][0][:] = [FloatObject(v) for v in (1, 0, 0)]
        colours = colours[:-2]
    for args, op in colours:
        level = red_level(args)
        if cover and op == b"RG" and level:
            # Keep the grid and constellation lines behind the stars.
            level = 155 if args[0] < 0.3 else 105
        elif cover and 0.78 < args[0] < 0.9:
            level = 62
        args[:] = [FloatObject(v) for v in (level / 255, 0, 0)]
    stream.operations = operations
    return stream.get_data()


def render_red_light_pdf(source: Path, destination: Path):
    original = PdfReader(source)
    writer = PdfWriter(clone_from=original)
    writer.add_metadata({"/Title": original.metadata.title + " | Red light screen edition"})
    # The instructions page uses the same two equipment symbols as the tables.
    instructions = writer.pages[1]
    equipment = {
        instructions["/Resources"]["/XObject"].raw_get(args[0]).idnum
        for args, op in instructions.get_contents().operations
        if op == b"Do"
    }
    seen = set()
    for number, page in enumerate(writer.pages):
        # Extend the black background beyond the trim to avoid a white edge.
        box = page.mediabox
        background = f"q 0 0 0 rg -2 -2 {float(box.width) + 4} {float(box.height) + 4} re f Q\n"
        page["/Contents"].set_data(
            background.encode() + recolour(page.get_contents(), cover=number == 0)
        )
        for ref in page["/Resources"]["/XObject"].values():
            if ref.idnum in seen:
                continue
            seen.add(ref.idnum)
            obj = ref.get_object()
            if obj["/Subtype"] == "/Form":
                obj.set_data(recolour(ContentStream(obj, writer)))
            elif obj.get("/ColorSpace") == "/DeviceRGB":
                # Retain native resolution and transparency, suppress green and blue.
                floor = 0.82 if ref.idnum in equipment else 0
                obj[NameObject("/Decode")] = ArrayObject(
                    FloatObject(v) for v in (floor, 1, 0, 0, 0, 0)
                )
            else:
                raise ValueError(f"Unexpected artwork in {source.name} on page {number + 1}")
    with TemporaryDirectory(dir=destination.parent) as tmp:
        proof = Path(tmp) / destination.name
        writer.write(proof)
        result = PdfReader(proof)
        for i, (before, after) in enumerate(zip(original.pages, result.pages, strict=True), 1):
            if before.mediabox != after.mediabox or before.extract_text() != after.extract_text():
                raise ValueError(f"Page {i} changed in {source.name}")
        proof.replace(destination)
    print(f"Verified text and page sizes on {len(result.pages)} pages", flush=True)
