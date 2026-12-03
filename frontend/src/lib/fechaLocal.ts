/** "YYYY-MM-DD" en la zona del navegador. La API manda las fechas-hora en UTC sin sufijo de zona. */
export function fechaLocal(valor: string | null): string | null {
  if (!valor) return null
  if (valor.length === 10) return valor
  const conZona = /(Z|[+-]\d{2}:?\d{2})$/.test(valor) ? valor : `${valor}Z`
  return new Date(conZona).toLocaleDateString("en-CA")
}
