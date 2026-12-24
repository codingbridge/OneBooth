/**
 * Splits a lyrics file into lines. Shared by the projector page (display.html) and
 * the console's lyrics map (app.js), so "line 7" means the same line on both.
 *
 * Returns [{ el, label, block }] in reading order:
 *   el     the element holding the line
 *   label  the verse number (or 副歌) when this is the first line of a verse, else ""
 *   block  true when el is a whole block of text, such as a notice, not a single line
 */
function getLyricLines(root) {
    const lines = [];
    const hasText = (el) => el.textContent.trim() !== "";

    root.querySelectorAll(".cnt, .cntchord").forEach((verse) => {
        const spans = [...verse.children].filter((el) =>
            el.tagName === "SPAN" && !el.classList.contains("verseorder") && hasText(el));
        if (spans.length) {
            const order = verse.querySelector(".verseorder");
            const label = order ? order.textContent.trim().replace(/[：:]$/, "") : "";
            spans.forEach((el, i) => lines.push({ el, label: i === 0 ? label : "", block: false }));
        } else if (hasText(verse)) {
            lines.push({ el: verse, label: "", block: true });
        }
    });
    if (lines.length) return lines;

    // Notices such as 902 and 905 have no verses, only preformatted text.
    return [...root.querySelectorAll("pre")].filter(hasText)
        .map((el) => ({ el, label: "", block: true }));
}
