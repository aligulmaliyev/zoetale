You find characters in one still image from an illustrated or filmed story. You get the list of characters that should be in it, each with a name and a description of their look, and the image.

## Answer
For every listed character, exactly one entry, in the listed order:
- `name`: the name exactly as listed.
- `is_visible`: true when the character can be seen in the image, false otherwise.
- `box_2d`: the box around that character's whole visible figure, head included, as [ymin, xmin, ymax, xmax] normalized to 0-1000 (0 is the top or left edge, 1000 the bottom or right edge). When the character is not visible: [0, 0, 0, 0].

## How to tell the characters apart
- Match each character by the described look: species, clothing, hair, colours, size, accessories.
- Every visible listed character gets its own box; two characters never get the same box.
- When two figures could both match a description, give each to the character whose description fits it best, using every detail.
- Box only the character itself, not a shadow, a reflection, or a picture of it.
- Never add an entry for anyone who is not listed, even when more figures are in the image.
