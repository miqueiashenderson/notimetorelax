(function () {
    const dropzone = document.getElementById("dropzone");
    const fileInput = document.getElementById("fileInput");
    const erro = document.getElementById("erro");
    const preview = document.getElementById("preview");
    const sucesso = document.getElementById("sucesso");
    const btnConfirmar = document.getElementById("btnConfirmar");
    const txtNome = document.getElementById("txtNome");
    const aviso = document.getElementById("aviso");
    const slug = dropzone ? dropzone.dataset.slug : "";

    let extractedData = null;

    function normName(s) {
        return (s || "").trim().toLowerCase()
            .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
            .replace(/[^a-z0-9]/g, "");
    }

    function showErro(msg) {
        erro.textContent = msg;
        erro.style.display = "block";
    }

    function resetUpload() {
        erro.style.display = "none";
        aviso.style.display = "none";
        preview.classList.remove("show");
        sucesso.style.display = "none";
        dropzone.style.display = "block";
        dropzone.classList.remove("has-file");
        fileInput.value = "";
        extractedData = null;
        const textEl = dropzone.querySelector(".text");
        if (textEl) { textEl.innerHTML = "Arraste o PDF aqui ou <b>clique para selecionar</b>"; }
    }

    dropzone.addEventListener("click", function () { fileInput.click(); });
    dropzone.addEventListener("dragover", function (e) { e.preventDefault(); dropzone.classList.add("dragover"); });
    dropzone.addEventListener("dragleave", function () { dropzone.classList.remove("dragover"); });
    dropzone.addEventListener("drop", function (e) {
        e.preventDefault();
        dropzone.classList.remove("dragover");
        if (e.dataTransfer.files.length) { handleFile(e.dataTransfer.files[0]); }
    });
    fileInput.addEventListener("change", function () {
        if (fileInput.files.length) { handleFile(fileInput.files[0]); }
    });
    const btnCancelar = document.getElementById("btnCancelar");
    if (btnCancelar) { btnCancelar.addEventListener("click", resetUpload); }

    async function handleFile(file) {
        if (!file.name.toLowerCase().endsWith(".pdf")) {
            showErro("Apenas arquivos PDF são aceitos.");
            return;
        }

        erro.style.display = "none";
        aviso.style.display = "none";
        preview.classList.remove("show");
        sucesso.style.display = "none";
        dropzone.style.display = "block";
        dropzone.classList.add("has-file");
        const textEl = dropzone.querySelector(".text");
        if (textEl) { textEl.innerHTML = 'Processando <span class="spinner"></span>'; }

        const form = new FormData();
        form.append("file", file);

        try {
            const r = await fetch("/api/workspace/" + encodeURIComponent(slug) + "/upload?preview=true", {
                method: "POST",
                body: form
            });
            const data = await r.json();

            if (data && data.erro) {
                showErro(data.erro);
                dropzone.style.display = "block";
                dropzone.classList.remove("has-file");
                if (textEl) { textEl.innerHTML = "Arraste o PDF aqui ou <b>clique para selecionar</b>"; }
                fileInput.value = "";
                return;
            }

            extractedData = data;
            const pdfName = data.nome || "";
            if (pdfName && !txtNome.value.trim()) {
                txtNome.value = pdfName;
            }

            document.getElementById("pvNome").textContent = txtNome.value.trim();
            document.getElementById("pvCurso").textContent = data.curso;
            document.getElementById("pvTotal").textContent = data.total + " horários";

            const nomeDigitado = txtNome.value.trim();
            const match = normName(nomeDigitado) === normName(pdfName);
            const pvPdfNomeRow = document.getElementById("pvPdfNomeRow");
            if (pdfName && !match) {
                document.getElementById("pvPdfNome").textContent = pdfName;
                if (pvPdfNomeRow) { pvPdfNomeRow.style.display = ""; }
                aviso.innerHTML = "Atenção: o PDF identifica <b>" + esc(pdfName) + "</b>, que é diferente do nome que você digitou. Se este for o seu PDF, pode continuar do mesmo jeito.";
                aviso.style.display = "block";
                btnConfirmar.textContent = "Confirmar e salvar do mesmo jeito";
            } else {
                document.getElementById("pvPdfNome").textContent = "";
                if (pvPdfNomeRow) { pvPdfNomeRow.style.display = "none"; }
                btnConfirmar.textContent = "Confirmar e salvar";
            }

            dropzone.style.display = "none";
            preview.classList.add("show");
        } catch (err) {
            showErro("Erro ao processar o PDF. Verifique se é um comprovante SIGAA válido.");
            dropzone.style.display = "block";
            dropzone.classList.remove("has-file");
            fileInput.value = "";
        }
    }

    btnConfirmar.addEventListener("click", async function () {
        if (!extractedData) { return; }
        if (!txtNome.value.trim()) {
            showErro("Digite seu nome antes de salvar.");
            txtNome.focus();
            btnConfirmar.disabled = false;
            btnConfirmar.textContent = "Confirmar e salvar";
            return;
        }
        btnConfirmar.disabled = true;
        btnConfirmar.innerHTML = '<span class="spinner"></span> Salvando...';

        try {
            const r = await fetch("/api/workspace/" + encodeURIComponent(slug) + "/members", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    nome: txtNome.value.trim(),
                    curso: extractedData.curso,
                    busy: extractedData.busy,
                    force: true
                })
            });
            const data = await r.json();

            if (data && data.erro) {
                showErro(data.erro);
                btnConfirmar.disabled = false;
                btnConfirmar.textContent = "Confirmar e salvar";
                return;
            }

            preview.classList.remove("show");
            aviso.style.display = "none";
            sucesso.style.display = "block";
        } catch (err) {
            showErro("Erro ao salvar. Tente novamente.");
            btnConfirmar.disabled = false;
            btnConfirmar.textContent = "Confirmar e salvar";
        }
    });
})();