use pyo3::prelude::*;

pub mod permissions;
pub mod schemas;

/// Version del crate nativo de reglas de Atenea.
#[pyfunction]
fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

/// Modulo PyO3 `atenea_rules`.
#[pymodule]
fn atenea_rules(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(version, m)?)?;
    schemas::register(m)?;
    permissions::register(m)?;
    Ok(())
}
