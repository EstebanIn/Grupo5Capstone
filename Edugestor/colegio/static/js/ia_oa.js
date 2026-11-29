// Selector de OA oficiales: agrupa por eje, permite buscar y muestra el texto completo.
// Mejora el <select name="oa"> nativo, que sigue siendo el que se envía con el formulario.
(function () {
  const normalizar = t => String(t || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  const crear = (etiqueta, clase, texto) => {
    const el = document.createElement(etiqueta);
    if (clase) el.className = clase;
    if (texto !== undefined) el.textContent = texto;
    return el;
  };

  document.querySelectorAll('select[data-oa-selector]').forEach(select => {
    let datos;
    try { datos = JSON.parse(select.dataset.oaSelector); } catch (e) { return; }
    const form = select.form;
    const carga = form && form.querySelector('[name=carga]');
    const objetivo = form && form.querySelector('[name=objetivo]');
    const etiquetaObjetivo = objetivo && form.querySelector(`label[for="${objetivo.id}"]`);
    const textoEtiquetaObjetivo = etiquetaObjetivo ? etiquetaObjetivo.textContent : '';
    const todos = {};
    datos.catalogos.forEach(c => c.objetivos.forEach(oa => { todos[oa.codigo] = { ...oa, grupo: c.grupo }; }));

    const raiz = crear('div', 'oa-selector');
    const elegido = crear('div', 'oa-elegido');
    const panel = crear('div', 'oa-panel');
    const buscador = crear('input', 'oa-buscar');
    buscador.type = 'search';
    buscador.placeholder = 'Buscar por número o palabra: fracciones, OA 8, división…';
    buscador.setAttribute('aria-label', 'Buscar OA');
    const lista = crear('div', 'oa-lista');
    lista.setAttribute('role', 'listbox');
    panel.append(buscador, lista);
    raiz.append(elegido, panel);
    select.after(raiz);
    select.hidden = true;

    const abrir = abierto => {
      panel.hidden = !abierto;
      raiz.classList.toggle('abierto', abierto);
      if (abierto) { buscador.value = ''; pintarLista(); }
      pintarElegido();
      if (abierto) buscador.focus({ preventScroll: true });
    };

    function grupoActual() {
      if (!carga || !carga.value) return null;          // sin curso elegido: se muestran todos
      return datos.cargas[carga.value] || '';           // '' = curso sin OA cargados
    }

    function elegir(codigo) {
      select.value = codigo;
      select.dispatchEvent(new Event('change', { bubbles: true }));
      abrir(false);
    }

    function pintarElegido() {
      elegido.replaceChildren();
      const oa = todos[select.value];
      const cambiar = crear('button', 'oa-cambiar', panel.hidden ? 'Cambiar' : 'Cerrar');
      cambiar.type = 'button';
      cambiar.addEventListener('click', () => abrir(panel.hidden));
      const cuerpo = crear('div', 'oa-elegido-cuerpo');
      if (oa) {
        const cabeza = crear('div', 'oa-elegido-cabeza');
        cabeza.append(crear('span', 'oa-chip', `OA ${oa.numero || oa.codigo}`), crear('span', 'oa-eje', oa.eje),
                      crear('span', 'oa-codigo', oa.codigo));
        cuerpo.append(cabeza, crear('p', 'oa-texto', oa.texto));
      } else {
        const cabeza = crear('div', 'oa-elegido-cabeza');
        cabeza.append(crear('span', 'oa-chip personal', 'Personalizado'));
        cuerpo.append(cabeza, crear('p', 'oa-texto', 'Sin OA oficial: escribe tu objetivo en el campo de abajo.'));
      }
      elegido.classList.toggle('vacio', !oa);
      elegido.append(cuerpo, cambiar);
      if (etiquetaObjetivo) etiquetaObjetivo.textContent = oa ? 'Foco dentro del OA (opcional)' : textoEtiquetaObjetivo;
    }

    function opcion(codigo, contenido, extraClase) {
      const b = crear('button', 'oa-opcion' + (extraClase ? ' ' + extraClase : ''));
      b.type = 'button';
      b.setAttribute('role', 'option');
      b.setAttribute('aria-selected', String(select.value === codigo));
      b.append(...contenido);
      b.addEventListener('click', () => elegir(codigo));
      return b;
    }

    function pintarLista() {
      lista.replaceChildren();
      const filtro = normalizar(buscador.value.trim());
      const grupo = grupoActual();
      lista.append(opcion('', [crear('span', 'oa-chip personal', 'Propio'),
        crear('span', 'oa-opcion-texto', 'Objetivo personalizado (lo escribo abajo)')], 'oa-personal'));
      if (grupo === '') {
        lista.append(crear('p', 'oa-nota', 'Este curso y asignatura aún no tienen OA oficiales cargados. Usa un objetivo personalizado.'));
        return;
      }
      let total = 0;
      datos.catalogos.filter(c => grupo === null || c.grupo === grupo).forEach(c => {
        const ejes = new Map();
        c.objetivos.forEach(oa => {
          const buscable = normalizar(`oa ${oa.numero} ${oa.codigo} ${oa.eje} ${oa.texto}`);
          if (filtro && !filtro.split(/\s+/).every(p => buscable.includes(p))) return;
          if (!ejes.has(oa.eje)) ejes.set(oa.eje, []);
          ejes.get(oa.eje).push(oa);
        });
        if (!ejes.size) return;
        if (grupo === null && datos.catalogos.length > 1) lista.append(crear('div', 'oa-curso', c.grupo));
        ejes.forEach((oas, eje) => {
          const titulo = crear('div', 'oa-eje-titulo', eje || 'Otros');
          titulo.append(crear('span', 'oa-cuenta', String(oas.length)));
          lista.append(titulo);
          oas.forEach(oa => {
            total += 1;
            const texto = crear('span', 'oa-opcion-texto', oa.texto);
            const b = opcion(oa.codigo, [crear('span', 'oa-chip', `OA ${oa.numero || oa.codigo}`), texto]);
            b.title = `${oa.codigo} · ${oa.texto}`;
            lista.append(b);
          });
        });
      });
      if (!total && filtro) lista.append(crear('p', 'oa-nota', 'Ningún OA coincide con la búsqueda.'));
    }

    buscador.addEventListener('input', pintarLista);
    buscador.addEventListener('keydown', e => {
      if (e.key === 'Escape') { e.preventDefault(); abrir(false); }
      if (e.key === 'Enter') {            // Enter elige el primer OA visible, no envía el formulario
        e.preventDefault();
        const primero = lista.querySelector('.oa-opcion:not(.oa-personal)');
        if (primero) primero.click();
      }
    });
    if (carga) carga.addEventListener('change', () => {
      const oa = todos[select.value];
      const grupo = grupoActual();
      if (oa && grupo !== null && oa.grupo !== grupo) select.value = '';
      pintarLista(); pintarElegido();
    });

    panel.hidden = Boolean(select.value);
    pintarLista();
    pintarElegido();
  });
})();
