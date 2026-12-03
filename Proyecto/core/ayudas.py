"""Consejos breves que enseñan a usar cada sección de AgroAsesor sin instrucciones externas."""

AYUDAS = {
    'bienvenida': {
        'titulo': 'Bienvenido a AgroAsesor: así se trabaja',
        'resumen': 'Primeros pasos en AgroAsesor',
        'pasos': [
            'Registra tu predio y dibuja su contorno en el mapa.',
            'Divide el predio en potreros y asigna un cultivo a cada uno.',
            'Calcula insumos y programa tus labores.',
        ],
    },
    'predios': {
        'titulo': 'Cómo registrar un predio',
        'resumen': '¿Cómo registro un predio?',
        'pasos': [
            'Presiona «Registrar predio» y dibuja tu campo en el mapa: la superficie se calcula sola.',
            'Agrega sus potreros y asigna un cultivo a cada uno.',
            'Completa la siembra y cosecha: cada tarjeta dice qué falta y te lleva a hacerlo.',
        ],
        # Acceso directo al formulario (nombre de la ruta de Django).
        'accion': {'texto': 'Registrar predio', 'ruta': 'predio_create'},
    },
    'potreros': {
        'titulo': 'Cómo dividir el terreno en potreros',
        'resumen': '¿Cómo divido el predio en potreros?',
        'pasos': [
            'Agrega cada potrero y dibújalo dentro del contorno del predio.',
            'Asígnale un cultivo y registra su siembra y cosecha.',
        ],
    },
    'calculadora': {
        'titulo': 'Cómo usar la calculadora',
        'resumen': '¿Cómo uso la calculadora?',
        'pasos': [
            'Elige el potrero y el insumo: la superficie y la dosis documentada se proponen solas.',
            'Ajusta la dosis, presiona «Calcular ahora» y descarga el PDF.',
        ],
    },
    'actividades': {
        'titulo': 'Cómo programar y registrar labores',
        'resumen': '¿Cómo programo una labor?',
        'pasos': [
            'Presiona «Programar labor» y elige potrero, tipo de labor y fecha.',
            'Al realizarla, márcala como completada y registra insumo y dosis.',
        ],
    },
    'calendario': {
        'titulo': 'Cómo usar el calendario',
        'resumen': '¿Cómo uso el calendario?',
        'pasos': [
            'Toca un día para ver sus siembras, cosechas y labores. Verde es siembra, café cosecha, azul labor pendiente y rojo atrasada.',
            'En «Mis potreros» completa lo que falte: el cultivo y las fechas de siembra y cosecha.',
        ],
    },
    'reportes': {
        'titulo': 'Cómo consultar y descargar información',
        'resumen': '¿Cómo descargo un reporte?',
        'pasos': [
            'Elige el tipo de reporte y filtra por predio o fechas.',
            'Descárgalo en PDF o CSV.',
        ],
    },
}
