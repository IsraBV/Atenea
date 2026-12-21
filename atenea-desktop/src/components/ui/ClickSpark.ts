export function spawnClickSpark(x: number, y: number, color = "#7DD3FC"): void {
  if (document.body.classList.contains("game-mode")) return;
  const count = 8;
  for (let i = 0; i < count; i++) {
    const dot = document.createElement("div");
    dot.style.position = "fixed";
    dot.style.left = `${x}px`;
    dot.style.top = `${y}px`;
    dot.style.width = "4px";
    dot.style.height = "4px";
    dot.style.borderRadius = "999px";
    dot.style.background = i % 2 === 0 ? color : "#C084FC";
    dot.style.pointerEvents = "none";
    dot.style.zIndex = "9999";
    dot.style.boxShadow = `0 0 8px ${color}`;
    document.body.appendChild(dot);

    const angle = (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.35;
    const dist = 16 + Math.random() * 20;
    const dx = Math.cos(angle) * dist;
    const dy = Math.sin(angle) * dist;

    dot
      .animate(
        [
          { transform: "translate(-50%, -50%) scale(1)", opacity: 0.95 },
          {
            transform: `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px)) scale(0)`,
            opacity: 0,
          },
        ],
        { duration: 360, easing: "cubic-bezier(0.22, 1, 0.36, 1)" }
      )
      .addEventListener("finish", () => dot.remove());
  }
}
