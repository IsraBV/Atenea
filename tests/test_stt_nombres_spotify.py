"""El STT no debe deformar nombres de canciones/artistas al pedir Spotify."""
from app.voz import stt_local


def test_corrige_la_cancion_quiuboles_que_de_c_kan_y_dharius():
    transcripcion = "Pon la canción de Cubeless de CK Nidarius en Spotify."

    assert stt_local.aplicar_correcciones_musica(transcripcion) == (
        "Pon la canción de Quiuboles Que de C-Kan y Dharius en Spotify."
    )


def test_acepta_la_frase_correcta_sin_cambiarla():
    frase = "Pon la canción de Quiuboles Que de C-Kan y Dharius en Spotify."

    assert stt_local.aplicar_correcciones_musica(frase) == frase


def test_no_reescribe_conversacion_normal():
    frase = "Nunca abri Valorant, estuve en Rocket League."

    assert stt_local.aplicar_correcciones_musica(frase) == frase
