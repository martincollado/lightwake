# Claves propias (BYOK): cláusula para los términos legales

**Pendiente de revisión del dueño antes de publicarse.** El repositorio no tiene página de términos (los
documentos legales los pone el operador de cada instancia, ver `apps/web/src/lib/legal.ts`), así que la
cláusula se deja aquí para pegarla donde corresponda. `{Titular}` / `{Owner}` es el responsable del
servicio y lo rellena quien lo opera.

La versión del aviso que ve el usuario en Ajustes › Integraciones es `BYOK_TERMS_VERSION`
(`packages/shared-domain/src/lightwake_domain/byok.py`, `apps/web/src/lib/byok.ts`). Si este texto cambia,
sube la versión: la web vuelve a pedir la aceptación y la API rechaza una clave enviada con la anterior.
Se registra, cada vez que se guarda una clave: quién aceptó, cuándo (UTC) y qué versión
(`provider_keys.terms_*` y la entrada `provider_key.set` del registro de auditoría).

## ES — «Claves de terceros aportadas por el cliente (BYOK)»

1. El Cliente puede configurar en el Servicio claves de API o credenciales de proveedores de terceros (por ejemplo Google, OpenAI o Anthropic). El Servicio usa esas Credenciales solo para hacer, en nombre del Cliente, las llamadas que el propio Cliente o sus usuarios inician.
2. La relación con el Proveedor es exclusivamente del Cliente. El Proveedor factura directamente al Cliente todo uso, coste, cuota o cargo que generen las Credenciales. {Titular} no es parte de esa relación y no asume ninguno de esos costes.
3. El Cliente debe:
   (a) configurar en su cuenta del Proveedor límites de gasto y alertas adecuados;
   (b) usar Credenciales dedicadas y restringidas al mínimo necesario, cuando el Proveedor lo permita;
   (c) revocar y sustituir sin demora cualquier Credencial que crea comprometida.
4. {Titular} guarda las Credenciales cifradas, no las muestra una vez guardadas y aplica medidas técnicas razonables contra su uso no autorizado. Con el alcance que permita la ley aplicable, {Titular} no responde de cargos, consumos o daños en la cuenta del Proveedor derivados de:
   (i) el uso de las Credenciales por el Cliente o sus usuarios;
   (ii) la falta de límites de gasto o alertas;
   (iii) el compromiso de las Credenciales fuera de los sistemas de {Titular};
   (iv) cambios de precio o de condiciones del Proveedor.
   Esto no limita la responsabilidad que no pueda excluirse por ley, como la derivada de dolo o culpa grave.
5. El Cliente acepta esta cláusula de forma expresa al guardar cada Credencial. {Titular} conserva la constancia de esa aceptación (usuario, fecha y versión del texto).

## EN — "Customer-provided third-party keys (BYOK)"

1. Customer may configure in the Service API keys or credentials of third-party providers (for example Google, OpenAI or Anthropic). The Service uses those Credentials solely to make, on Customer's behalf, the calls that Customer or its users initiate.
2. The relationship with the Provider is solely Customer's. The Provider bills Customer directly for all usage, costs, quotas or charges incurred with the Credentials. {Owner} is not a party to that relationship and bears none of those costs.
3. Customer shall:
   (a) configure appropriate spend limits and alerts in its Provider account;
   (b) use dedicated Credentials restricted to the minimum necessary, where the Provider allows it;
   (c) promptly revoke and replace any Credential it believes compromised.
4. {Owner} stores Credentials encrypted, never displays them once saved, and applies reasonable technical measures against unauthorised use. To the extent permitted by applicable law, {Owner} is not liable for charges, consumption or damages in Customer's Provider account arising from:
   (i) use of the Credentials by Customer or its users;
   (ii) the absence of spend limits or alerts;
   (iii) compromise of the Credentials outside {Owner}'s systems;
   (iv) Provider price or term changes.
   This does not limit liability that cannot be excluded by law, such as for wilful misconduct or gross negligence.
5. Customer expressly accepts this clause each time it saves a Credential. {Owner} keeps a record of that acceptance (user, date and text version).

## Guía de topes de gasto

Está en la ayuda de la app (Ayuda › Cuenta y plan › «Claves propias: tope de gasto y claves restringidas»),
enlazada desde el aviso. Texto comprobado contra la documentación oficial de cada proveedor el 2026-12-05;
las pantallas de los proveedores cambian, así que conviene revisarlo antes de publicar.
