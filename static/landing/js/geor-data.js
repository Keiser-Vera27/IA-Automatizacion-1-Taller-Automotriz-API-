// Datos de demostración para el simulador de consultas de Geor IA (ejemplos, no datos reales).
// Las cifras de técnicos se expresan en trabajos, que es lo que devuelve el ranking real de Geor.
export const GEOR_EXAMPLES = {
  "registro-vehiculo": {
    tag: "Operación registrada",
    question: "“Ingresa un Kia Sportage placa GBA-1234 para cambio de embrague con Luis por $180.”",
    summary: "Orden registrada correctamente en el tablero diario:",
    items: [
      { label: "Placa", value: "GBA-1234 (Kia Sportage)" },
      { label: "Servicio", value: "Cambio de embrague, $180.00" },
      { label: "Técnico asignado", value: "Luis" },
      { label: "Estado", value: "Pendiente en patio" }
    ]
  },
  "registro-gasto": {
    tag: "Egreso asentado en caja",
    question: "“Registra un gasto de $40 en pastillas de freno para la Hilux.”",
    summary: "Gasto registrado y descontado del saldo neto del día:",
    items: [
      { label: "Concepto", value: "Pastillas de freno (Hilux)" },
      { label: "Monto egresado", value: "$40.00 USD" },
      { label: "Impacto", value: "Actualizado en Caja y finanzas" }
    ]
  },
  "consulta-placa": {
    tag: "Historial por placa",
    question: "“¿Quién trabajó el embrague del GBA-1234 y cuándo fue su última visita?”",
    summary: "Registro encontrado para la placa GBA-1234:",
    items: [
      { label: "Técnico responsable", value: "Luis" },
      { label: "Monto facturado", value: "$180.00 USD" },
      { label: "Última visita", value: "15 de junio, 4 visitas acumuladas" },
      { label: "Garantía", value: "Vigente (condiciones registradas)" }
    ]
  },
  "top-tecnicos": {
    tag: "Métricas de equipo",
    question: "“Dame el top 3 de técnicos que más han generado este mes, con cifras y trabajos.”",
    summary: "Top 3 de técnicos por facturación acumulada del mes:",
    items: [
      { label: "1. Luis", value: "$1,420.00 en 7 trabajos" },
      { label: "2. Marco", value: "$980.00 en 5 trabajos" },
      { label: "3. Andrés", value: "$740.00 en 4 trabajos" }
    ]
  },
  "top-clientes": {
    tag: "Clientes recurrentes",
    question: "“¿Cuáles son los 3 clientes que más han gastado en nuestro taller?”",
    summary: "Top 3 de clientes según historial de órdenes:",
    items: [
      { label: "1. Roberto Cedeño", value: "$860.00 en 5 visitas" },
      { label: "2. Carlos Mendoza", value: "$640.00 en 4 visitas" },
      { label: "3. Jorge Villacís", value: "$510.00 en 3 visitas" }
    ]
  }
};
