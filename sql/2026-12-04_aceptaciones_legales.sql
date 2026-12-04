-- =============================================================================
-- MIGRACIÓN: registro de aceptaciones de Términos y Política de privacidad
-- Fecha: 2026-12-04
--
--   aceptaciones_legales : una fila por documento aceptado. Guarda quién
--   (usuario y correo), de qué taller, qué documento y versión, el texto exacto
--   de la casilla que marcó, cuándo, por qué medio, desde qué IP y navegador.
--
-- Es la prueba del consentimiento (art. 8 LOPDP). Por eso las filas no se
-- pueden modificar ni borrar (ni siquiera con la clave de servicio): solo se
-- agregan. Una nueva versión de un documento genera filas nuevas.
--
-- No modifica ninguna tabla existente. Es seguro ejecutarlo más de una vez.
-- EJECUTAR ANTES de subir el código que la usa (si no, la app deja pasar sin
-- pedir la aceptación y lo anota en el log).
-- =============================================================================

CREATE TABLE IF NOT EXISTS public.aceptaciones_legales (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    usuario_id      uuid NOT NULL,                 -- auth.users.id
    email           text,
    taller_id       uuid,                          -- sin FK: borrar un taller no debe tocar la prueba
    documento       text NOT NULL CHECK (documento IN ('terminos', 'privacidad')),
    version         text NOT NULL CHECK (char_length(version) <= 20),
    texto_aceptado  text NOT NULL CHECK (char_length(texto_aceptado) <= 500),
    medio           text NOT NULL CHECK (char_length(medio) <= 60),
    ip              text CHECK (char_length(ip) <= 64),
    user_agent      text CHECK (char_length(user_agent) <= 400),
    aceptado_en     timestamptz NOT NULL DEFAULT now()
);

-- "¿Este usuario ya aceptó la versión vigente?" y el historial por taller
CREATE INDEX IF NOT EXISTS aceptaciones_usuario_idx ON public.aceptaciones_legales (usuario_id, documento, version);
CREATE INDEX IF NOT EXISTS aceptaciones_taller_idx  ON public.aceptaciones_legales (taller_id, aceptado_en DESC);

-- Solo el backend (service role) lee y escribe; nadie desde el navegador.
ALTER TABLE public.aceptaciones_legales ENABLE ROW LEVEL SECURITY;

-- Registro de solo agregar: impedir UPDATE y DELETE para conservar la prueba.
CREATE OR REPLACE FUNCTION public.aceptaciones_legales_inmutable()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    RAISE EXCEPTION 'El registro de aceptaciones legales no se puede modificar ni borrar';
END;
$$;

DROP TRIGGER IF EXISTS aceptaciones_legales_sin_cambios ON public.aceptaciones_legales;
CREATE TRIGGER aceptaciones_legales_sin_cambios
    BEFORE UPDATE OR DELETE ON public.aceptaciones_legales
    FOR EACH ROW EXECUTE FUNCTION public.aceptaciones_legales_inmutable();
