(function () {
    const form = document.getElementById("loginForm");
    const slug = form ? form.dataset.slug : "";
    form.addEventListener("submit", async function (e) {
        e.preventDefault();
        const password = document.getElementById("password").value;
        const erro = document.getElementById("erro");
        erro.style.display = "none";
        try {
            const r = await fetch("/api/workspace/" + encodeURIComponent(slug) + "/auth", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ password: password })
            });
            const data = await r.json();
            if (data && data.ok) {
                window.location.href = "/workspace/" + encodeURIComponent(slug) + "/home";
            } else {
                erro.textContent = (data && data.erro) || "Senha incorreta.";
                erro.style.display = "block";
            }
        } catch (err) {
            erro.textContent = "Erro ao conectar. Tente novamente.";
            erro.style.display = "block";
        }
    });
})();