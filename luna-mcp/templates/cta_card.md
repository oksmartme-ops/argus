# cta_card

Warm gradient CTA card with badge → headline → subline → italic CTA. Best as the last slide of a carousel ("більше у профілі →").

## Variables

- `title` *(required)* — large serif headline
- `cta_text` *(required)* — italic call-to-action line at the bottom (e.g. "лід-магніт у профілі")
- `badge` *(optional)* — small pill at top (e.g. "FREE GUIDE" / "BONUS")
- `subline` *(optional)* — paragraph under the headline
- `handle` *(optional)* — small text below the CTA
- `gradient_from` *(optional, default "#fce6c4")* — gradient top-left
- `gradient_to` *(optional, default "#f0a060")* — gradient bottom-right
- `text_color` *(optional, default "#1a1a1a")*

## Example

```json
{
  "badge": "FREE GUIDE",
  "title": "Як перетворити reels на ліди",
  "subline": "5 кроків + готова таблиця-чекліст. Без вoди.",
  "cta_text": "у моєму профілі — слово \"гайд\"",
  "handle": "@my.brand"
}
```
