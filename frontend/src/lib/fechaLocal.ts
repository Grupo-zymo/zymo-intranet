/** "YYYY-MM-DD" en la zona del navegador. La API manda las fechas-hora en UTC sin sufijo de zona. */
export function fechaLocal(valor: string | null): string | null {
  if (!valor) return null
  if (valor.length === 10) return valor
  const conZona = /(Z|[+-]\d{2}:?\d{2})$/.test(valor) ? valor : `${valor}Z`
  return new Date(conZona).toLocaleDateString("en-CA")
}

const FORMATO = new Intl.DateTimeFormat("es-CO", { day: "2-digit", month: "2-digit", year: "numeric" })

/** La misma fecha, para mostrar: "03/12/2026". */
export function fechaCorta(valor: string | null): string | null {
  const dia = fechaLocal(valor)
  if (!dia) return null
  const [a, m, d] = dia.split("-").map(Number)
  return FORMATO.format(new Date(a, m - 1, d))
}
