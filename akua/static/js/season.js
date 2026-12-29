// Mostrar la selección en centavos. El servidor vuelve a calcular cada saldo.
document.querySelectorAll("form[data-sum]").forEach(form => {
  const options = Array.from(form.querySelectorAll("[data-cents]:not(:disabled)"));
  const all = form.querySelector("[data-all]");
  const count = form.querySelector("[data-count]");
  const confirm = form.querySelector("[name=confirmo]");
  const update = () => {
    const chosen = options.filter(input => input.checked);
    const cents = chosen.reduce((sum, input) => sum + BigInt(input.dataset.cents), 0n);
    const pesos = (cents / 100n).toLocaleString("es-AR");
    form.querySelector("output").textContent = "$ " + pesos + "," + String(cents % 100n).padStart(2,"0");
    form.querySelector("button[type=submit]").disabled = !chosen.length;
    if (all) {
      all.checked = chosen.length === options.length;
      all.indeterminate = chosen.length > 0 && !all.checked;
    }
    if (count) count.textContent = chosen.length === 1 ? "1 seña" : chosen.length + " señas";
  };
  form.addEventListener("change", event => {
    if (event.target === all) options.forEach(input => input.checked = all.checked);
    if (event.target !== confirm) confirm.checked = false;
    update();
  });
  update();
  window.addEventListener("pageshow", update);
});
