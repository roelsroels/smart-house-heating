"""Verify the Pillow build used by the isolated Home Assistant test runtime."""

from PIL import Image, ImageMath, __version__


def main():
    """Check the upstream ImageMath regression from python-pillow/Pillow#10641."""
    if __version__ != "13.1.0.dev0":
        raise SystemExit(f"Expected the pinned Pillow source build, found {__version__}")

    left = Image.new("I", (1, 1), -(2**31))
    right = Image.new("I", (1, 1), -1)
    quotient = ImageMath.lambda_eval(lambda args: args["a"] / args["b"], a=left, b=right)
    remainder = ImageMath.lambda_eval(lambda args: args["a"] % args["b"], a=left, b=right)
    if quotient.getpixel((0, 0)) != -(2**31) or remainder.getpixel((0, 0)) != 0:
        raise SystemExit("Pillow ImageMath regression check failed")
    print(f"Verified Pillow {__version__} ImageMath division and modulo")


if __name__ == "__main__":
    main()
