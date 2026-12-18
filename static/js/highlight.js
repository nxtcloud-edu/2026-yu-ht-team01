/* XSS 안전 원문 지뢰 하이라이트 및 Diff 렌더러 */

const OfficeHighlight = (() => {
  function renderMinefieldText(container, originalText, mines, onMineClick) {
    container.textContent = "";
    const sorted = [...(mines || [])]
      .filter((m) => Number.isInteger(m.start) && Number.isInteger(m.end) && m.end > m.start)
      .sort((a, b) => a.start - b.start);

    let cursor = 0;
    for (const mine of sorted) {
      const start = Math.max(cursor, Math.min(mine.start, originalText.length));
      const end = Math.max(start, Math.min(mine.end, originalText.length));
      if (start > cursor) {
        container.appendChild(document.createTextNode(originalText.slice(cursor, start)));
      }
      if (end > start) {
        const mark = document.createElement("mark");
        mark.className = `mine-mark ${mine.severity === "high" ? "high" : "medium"}`;
        mark.dataset.mineId = mine.id;
        mark.title = `${mine.category}: ${mine.reason}`;
        mark.textContent = originalText.slice(start, end);
        mark.addEventListener("click", () => {
          if (typeof onMineClick === "function") onMineClick(mine.id);
        });
        container.appendChild(mark);
        cursor = end;
      }
    }
    if (cursor < originalText.length) {
      container.appendChild(document.createTextNode(originalText.slice(cursor)));
    }
  }

  function renderDiff(container, segments) {
    container.textContent = "";
    for (const seg of segments || []) {
      const text = seg.text || "";
      if (!text) continue;
      if (seg.type === "remove") {
        const del = document.createElement("span");
        del.className = "diff-del";
        del.textContent = text;
        container.appendChild(del);
      } else if (seg.type === "add") {
        const add = document.createElement("span");
        add.className = "diff-add";
        add.textContent = text;
        container.appendChild(add);
      } else {
        container.appendChild(document.createTextNode(text));
      }
    }
  }

  return { renderMinefieldText, renderDiff };
})();
