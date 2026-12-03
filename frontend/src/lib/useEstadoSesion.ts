import { useEffect, useState } from "react"

/** useState que sobrevive a salir de la pantalla y volver, y a recargar. Vive lo que dure la pestaña del navegador. */
export function useEstadoSesion<T>(clave: string, inicial: T) {
  const [valor, setValor] = useState<T>(() => {
    try {
      const guardado = sessionStorage.getItem(clave)
      return guardado === null ? inicial : (JSON.parse(guardado) as T)
    } catch {
      return inicial
    }
  })

  useEffect(() => {
    try {
      sessionStorage.setItem(clave, JSON.stringify(valor))
    } catch {
      // Sin almacenamiento disponible la pantalla funciona igual, solo no recuerda.
    }
  }, [clave, valor])

  return [valor, setValor] as const
}
