function esc(s) {
    if (s === null || s === undefined) {
        return "";
    }
    return String(s)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

function fmtData(valor) {
    let texto = "";
    if (typeof valor === "string" && valor.length >= 10) {
        const parte = valor.slice(0, 10);
        if (/^\d{4}-\d{2}-\d{2}$/.test(parte)) {
            texto = parte.slice(8, 10) + "/" + parte.slice(5, 7) + "/" + parte.slice(0, 4);
        } else {
            texto = valor;
        }
    } else if (valor) {
        texto = String(valor);
    }
    return texto;
}

function fmtDataHora(valor) {
    let texto = fmtData(valor);
    if (typeof valor === "string" && valor.length >= 16 &&
        /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(valor)) {
        texto += " " + valor.slice(11, 13) + ":" + valor.slice(14, 16);
    }
    return texto;
}

function mascaraDataBr(texto) {
    let digitos = "";
    let resultado = "";
    if (texto !== null && texto !== undefined) {
        digitos = String(texto).replace(/\D/g, "").slice(0, 8);
    }
    if (digitos.length > 4) {
        resultado = digitos.slice(0, 2) + "/" + digitos.slice(2, 4) + "/" + digitos.slice(4);
    } else if (digitos.length > 2) {
        resultado = digitos.slice(0, 2) + "/" + digitos.slice(2);
    } else {
        resultado = digitos;
    }
    return resultado;
}

function brToIsoData(texto) {
    let resultado = "";
    let partes = null;
    if (typeof texto === "string") {
        partes = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(texto);
    }
    if (partes) {
        const dia = Number(partes[1]);
        const mes = Number(partes[2]);
        const ano = Number(partes[3]);
        const candidata = new Date(Date.UTC(ano, mes - 1, dia));
        if (candidata.getUTCFullYear() === ano && candidata.getUTCMonth() === mes - 1 &&
            candidata.getUTCDate() === dia) {
            resultado = partes[3] + "-" + partes[2] + "-" + partes[1];
        }
    }
    return resultado;
}

function normalizarCampoData(campo) {
    if (campo && campo.dataset && campo.dataset.dataBr !== "1") {
        const nativo = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");
        const valorInicial = campo.value;
        let iso = "";
        if (/^\d{4}-\d{2}-\d{2}$/.test(valorInicial)) {
            iso = valorInicial;
        }
        campo.dataset.dataBr = "1";
        campo.type = "text";
        campo.setAttribute("inputmode", "numeric");
        campo.setAttribute("autocomplete", "off");
        campo.setAttribute("placeholder", "DD/MM/AAAA");
        Object.defineProperty(campo, "value", {
            configurable: true,
            get: function () {
                return iso;
            },
            set: function (valor) {
                if (/^\d{4}-\d{2}-\d{2}$/.test(String(valor))) {
                    iso = String(valor);
                } else {
                    iso = brToIsoData(valor);
                }
                nativo.set.call(campo, iso ? fmtData(iso) : "");
            }
        });
        campo.value = valorInicial;
        campo.addEventListener("input", function () {
            const digitado = nativo.get.call(campo);
            const mascarado = mascaraDataBr(digitado);
            if (mascarado !== digitado) {
                nativo.set.call(campo, mascarado);
            }
            const novoIso = brToIsoData(mascarado);
            if (novoIso !== iso) {
                iso = novoIso;
                campo.dispatchEvent(new Event("change", { bubbles: true }));
            }
        });
        campo.addEventListener("blur", function () {
            nativo.set.call(campo, iso ? fmtData(iso) : "");
        });
    }
}

function normalizarCamposData(root) {
    let alvo = root;
    if (!alvo || !alvo.querySelectorAll) {
        alvo = document;
    }
    alvo.querySelectorAll('input[type="date"]').forEach(function (campo) {
        normalizarCampoData(campo);
    });
    if (alvo.matches && alvo.matches('input[type="date"]')) {
        normalizarCampoData(alvo);
    }
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
        normalizarCamposData();
    });
} else {
    normalizarCamposData();
}

async function fetchJSON(url, options) {
    const response = await fetch(url, Object.assign({ credentials: "same-origin" }, options || {}));
    let data = null;
    try {
        data = await response.json();
    } catch (e) {
        data = null;
    }
    if (!response.ok) {
        const erro = (data && data.erro) || ("Erro " + response.status);
        throw new Error(erro);
    }
    return data;
}

function confirmarAcao(mensagem, aoConfirmar) {
    let dialog = document.getElementById("confirmDialog");
    if (!dialog) {
        dialog = document.createElement("dialog");
        dialog.id = "confirmDialog";
        dialog.className = "confirm-dialog";
        dialog.innerHTML =
            '<form method="dialog" class="confirm-card">' +
            '<p id="confirmMsg"></p>' +
            '<div class="confirm-actions">' +
            '<button class="btn" id="confirmCancel" type="submit" value="cancel">Cancelar</button>' +
            '<button class="btn btn-danger" id="confirmOk" type="submit" value="ok">Confirmar</button>' +
            '</div></form>';
        document.body.appendChild(dialog);
        dialog.addEventListener("close", function () {
            if (dialog.returnValue === "ok" && typeof dialog._aoConfirmar === "function") {
                const acao = dialog._aoConfirmar;
                dialog._aoConfirmar = null;
                acao();
            }
        });
    }

    document.getElementById("confirmMsg").textContent = mensagem;
    dialog._aoConfirmar = aoConfirmar;
    dialog.returnValue = "";
    if (typeof dialog.showModal === "function") {
        dialog.showModal();
    } else {
        dialog.setAttribute("open", "");
    }
    const btnCancel = document.getElementById("confirmCancel");
    if (btnCancel) {
        btnCancel.focus();
    }
}

function toast(mensagem, erro) {
    let el = document.getElementById("toast");
    if (!el) {
        el = document.createElement("div");
        el.id = "toast";
        el.className = "toast";
        el.setAttribute("role", "status");
        el.setAttribute("aria-live", "polite");
        document.body.appendChild(el);
    }

    el.textContent = "";
    const texto = document.createElement("span");
    texto.textContent = mensagem;
    el.appendChild(texto);
    el.className = "toast show" + (erro ? " err" : "");

    clearTimeout(toast._timer);
    if (erro) {
        const fechar = document.createElement("button");
        fechar.type = "button";
        fechar.className = "toast-close";
        fechar.setAttribute("aria-label", "Fechar aviso");
        fechar.textContent = "×";
        fechar.addEventListener("click", function () {
            el.className = "toast";
        });
        el.appendChild(fechar);
    } else {
        toast._timer = setTimeout(function () {
            el.className = "toast";
        }, 4000);
    }
}

const SLUG_MAX_LEN = 40;

function slugify(text) {
    return String(text || "").toString().toLowerCase().trim()
        .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
        .replace(/[^\w\s-]/g, "")
        .replace(/[\s_-]+/g, "-")
        .replace(/^-+|-+$/g, "")
        .slice(0, SLUG_MAX_LEN)
        .replace(/-+$/g, "");
}

function initAppSidebarSwitch() {
    const btn = document.getElementById("btnSidebarBackToMenu");
    const panels = document.getElementById("sidebarPanels");
    if (!btn || !panels || btn.dataset.bound === "1") return;
    btn.dataset.bound = "1";

    function aplicar(view) {
        const menuAberto = view === "menu";
        panels.dataset.view = menuAberto ? "menu" : "projects";
        btn.setAttribute("aria-expanded", menuAberto ? "true" : "false");
        const label = document.getElementById("sidebarSwitchLabel");
        const hint = document.getElementById("sidebarSwitchHint");
        const icon = btn.querySelector(".sidebar-switch-icon");
        if (label) label.textContent = menuAberto ? "Áreas e projetos" : "Menu principal";
        if (hint) hint.textContent = menuAberto ? "voltar ao quadro" : "outras áreas";
        if (icon) {
            icon.innerHTML = menuAberto
                ? '<svg class="svg-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7"></rect><rect x="14" y="3" width="7" height="7"></rect><rect x="14" y="14" width="7" height="7"></rect><rect x="3" y="14" width="7" height="7"></rect></svg>'
                : '<svg class="svg-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="4" y1="6" x2="20" y2="6"></line><line x1="4" y1="12" x2="20" y2="12"></line><line x1="4" y1="18" x2="20" y2="18"></line></svg>';
        }
    }

    btn.addEventListener("click", function () {
        const atual = panels.dataset.view || "menu";
        aplicar(atual === "menu" ? "projects" : "menu");
    });
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initAppSidebarSwitch);
} else {
    initAppSidebarSwitch();
}