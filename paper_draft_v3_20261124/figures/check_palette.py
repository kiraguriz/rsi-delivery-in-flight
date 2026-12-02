"""Check the fill colors of the figures: can they be told apart, also with a color-vision deficiency?

Standard library only. For every pair of colors it prints the distance in OKLab (times 100) for normal vision and
for simulated protanopia, deuteranopia and tritanopia (Machado et al. 2009, full severity), and for every color its
contrast against the page. A pair passes at 15 or more for normal vision and 8 or more under each simulation.
A fill with contrast under 3 against the page needs an outline; the figures draw one.

    python3 check_palette.py
"""
import itertools
import sys

SURFACE = '#fcfcfb'
COLORS = {'started with the note': '#2a78d6', 'got the note while working': '#eb6834',
          'never held it / submitted': '#e4e3dd', 'gave up': '#a8408a', 'ran to the time limit': '#3d3c3a'}
OUTLINED = {'never held it / submitted'}

CVD = {'protan': ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
       'deutan': ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
       'tritan': ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602), (0.004733, 0.691367, 0.303900))}


def linear(hex_color):
    values = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in values]


def oklab(rgb):
    r, g, b = rgb
    l = (.4122214708 * r + .5363325363 * g + .0514459929 * b) ** (1 / 3)
    m = (.2119034982 * r + .6806995451 * g + .1073969566 * b) ** (1 / 3)
    s = (.0883024619 * r + .2817188376 * g + .6299787005 * b) ** (1 / 3)
    return (.2104542553 * l + .7936177850 * m - .0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + .4505937099 * s,
            .0259040371 * l + .7827717662 * m - .8086757660 * s)


def seen(rgb, kind):
    if kind == 'normal':
        return rgb
    return [min(1., max(0., sum(k * v for k, v in zip(row, rgb)))) for row in CVD[kind]]


def distance(a, b, kind):
    la, lb = oklab(seen(linear(a), kind)), oklab(seen(linear(b), kind))
    return 100 * sum((x - y) ** 2 for x, y in zip(la, lb)) ** .5


def luminance(hex_color):
    r, g, b = linear(hex_color)
    return .2126 * r + .7152 * g + .0722 * b


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def main():
    ok = True
    kinds = ('normal', 'protan', 'deutan', 'tritan')
    print(f"{'pair':58}" + ''.join(f'{k:>8}' for k in kinds))
    for (na, a), (nb, b) in itertools.combinations(COLORS.items(), 2):
        d = [distance(a, b, k) for k in kinds]
        passed = d[0] >= 15 and min(d[1:]) >= 8
        ok &= passed
        print(f"{na + ' / ' + nb:58}" + ''.join(f'{v:8.1f}' for v in d) + ('' if passed else '   FAIL'))
    print()
    for name, color in COLORS.items():
        c = contrast(color, SURFACE)
        note = '' if c >= 3 else ('   outlined' if name in OUTLINED else '   FAIL: needs an outline')
        ok &= c >= 3 or name in OUTLINED
        print(f'{name:30} {color}  contrast against the page {c:4.1f}{note}')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
