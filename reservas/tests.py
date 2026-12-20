from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.test import TestCase
from django.urls import reverse

from .disponibilidad import (
    MAX_CITAS_ACTIVAS,
    HoraNoDisponible,
    LimiteCitasAlcanzado,
    ahora_local,
    crear_cita,
    horas_disponibles,
)
from .models import Barbero, Cita, DiaLibre, HorarioBarbero, Servicio

Usuario = get_user_model()


class BaseDatos(TestCase):
    def setUp(self):
        self.servicio = Servicio.objects.create(nombre="Corte", duracion_minutos=60, precio=10000)
        ub = Usuario.objects.create_user("barbero", "b@x.cl", "clave-segura-123", rol=Usuario.Rol.BARBERO)
        self.barbero = Barbero.objects.create(usuario=ub)
        self.barbero.servicios.add(self.servicio)
        self.manana = ahora_local().date() + timedelta(days=1)
        HorarioBarbero.objects.create(
            barbero=self.barbero, dia_semana=self.manana.weekday(),
            hora_inicio=time(10, 0), hora_fin=time(13, 0),
        )
        self.cliente = Usuario.objects.create_user("cliente", "c@x.cl", "clave-segura-123")
        self.admin = Usuario.objects.create_user("jefe", "j@x.cl", "clave-segura-123", rol=Usuario.Rol.ADMIN)


class DisponibilidadTests(BaseDatos):
    def test_horas_dentro_del_horario(self):
        horas = horas_disponibles(self.barbero, self.servicio, self.manana)
        self.assertEqual(horas, [time(10, 0), time(10, 30), time(11, 0), time(11, 30), time(12, 0)])

    def test_cita_bloquea_horas_que_se_solapan(self):
        crear_cita(self.cliente, self.barbero, self.servicio, self.manana, time(11, 0))
        horas = horas_disponibles(self.barbero, self.servicio, self.manana)
        self.assertEqual(horas, [time(10, 0), time(12, 0)])

    def test_cita_cancelada_libera_hora(self):
        cita = crear_cita(self.cliente, self.barbero, self.servicio, self.manana, time(11, 0))
        cita.estado = Cita.Estado.CANCELADA
        cita.save()
        self.assertIn(time(11, 0), horas_disponibles(self.barbero, self.servicio, self.manana))

    def test_no_permite_doble_reserva(self):
        crear_cita(self.cliente, self.barbero, self.servicio, self.manana, time(10, 0))
        with self.assertRaises(HoraNoDisponible):
            crear_cita(self.cliente, self.barbero, self.servicio, self.manana, time(10, 30))

    def test_dia_libre_sin_horas(self):
        DiaLibre.objects.create(barbero=self.barbero, fecha=self.manana)
        self.assertEqual(horas_disponibles(self.barbero, self.servicio, self.manana), [])


class AccesoPorRolTests(BaseDatos):
    def test_cliente_agenda_por_la_web(self):
        self.client.force_login(self.cliente)
        r = self.client.post(reverse("reservas:agendar"), {
            "servicio": self.servicio.pk, "barbero": self.barbero.pk,
            "fecha": self.manana.isoformat(), "hora": "10:00",
        })
        self.assertRedirects(r, reverse("reservas:mis_citas"))
        self.assertEqual(Cita.objects.count(), 1)

    def test_api_disponibilidad(self):
        self.client.force_login(self.cliente)
        r = self.client.get(reverse("reservas:api_disponibilidad"), {
            "servicio": self.servicio.pk, "barbero": self.barbero.pk, "fecha": self.manana.isoformat(),
        })
        self.assertEqual(r.json()["horas"][0], "10:00")

    def test_cliente_no_entra_al_panel(self):
        self.client.force_login(self.cliente)
        r = self.client.get(reverse("reservas:panel"))
        self.assertRedirects(r, reverse("usuarios:inicio"), fetch_redirect_response=False)

    def test_barbero_ve_su_agenda_y_detalle(self):
        cita = crear_cita(self.cliente, self.barbero, self.servicio, self.manana, time(10, 0))
        self.client.force_login(self.barbero.usuario)
        r = self.client.get(reverse("reservas:agenda_barbero"), {"fecha": self.manana.isoformat()})
        self.assertContains(r, "Corte")
        r = self.client.get(reverse("reservas:cita_detalle", args=[cita.pk]))
        self.assertContains(r, self.cliente.email)

    def test_barbero_confirma_cita(self):
        cita = crear_cita(self.cliente, self.barbero, self.servicio, self.manana, time(10, 0))
        self.client.force_login(self.barbero.usuario)
        self.client.post(reverse("reservas:cambiar_estado", args=[cita.pk]), {"estado": "CONFIRMADA"})
        cita.refresh_from_db()
        self.assertEqual(cita.estado, Cita.Estado.CONFIRMADA)

    def test_admin_crea_barbero_y_horario(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("reservas:panel_barbero_crear"), {
            "first_name": "Pedro", "last_name": "Lagos", "username": "pedro",
            "email": "pedro@x.cl", "password": "Clave-Muy-Segura-9", "servicios": [self.servicio.pk],
            "activo": "on",
        })
        nuevo = Barbero.objects.get(usuario__username="pedro")
        self.assertRedirects(r, reverse("reservas:panel_horario", args=[nuevo.pk]))
        self.assertEqual(nuevo.usuario.rol, Usuario.Rol.BARBERO)

        datos = {"accion": "horario", "trabaja_0": "on", "inicio_0": "09:00", "fin_0": "18:00"}
        self.client.post(reverse("reservas:panel_horario", args=[nuevo.pk]), datos)
        self.assertTrue(nuevo.horarios.filter(dia_semana=0, activo=True).exists())

    def test_paginas_cargan(self):
        crear_cita(self.cliente, self.barbero, self.servicio, self.manana, time(10, 0))
        self.client.force_login(self.admin)
        for nombre in ["panel", "panel_barberos", "panel_servicios", "panel_citas", "panel_servicio_crear"]:
            self.assertEqual(self.client.get(reverse(f"reservas:{nombre}")).status_code, 200, nombre)
        self.client.force_login(self.cliente)
        for nombre in ["servicios", "barberos", "agendar", "mis_citas"]:
            self.assertEqual(self.client.get(reverse(f"reservas:{nombre}")).status_code, 200, nombre)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("reservas:home")).status_code, 200)
        self.assertEqual(self.client.get(reverse("usuarios:registro")).status_code, 200)


class ReglasClienteTests(BaseDatos):
    def test_limite_de_citas_activas(self):
        horas = [time(10, 0), time(11, 0), time(12, 0)]
        for h in horas[:MAX_CITAS_ACTIVAS]:
            crear_cita(self.cliente, self.barbero, self.servicio, self.manana, h)
        with self.assertRaises(LimiteCitasAlcanzado):
            crear_cita(self.cliente, self.barbero, self.servicio, self.manana, horas[MAX_CITAS_ACTIVAS])

    def test_cita_cancelada_no_cuenta_para_el_limite(self):
        primera = crear_cita(self.cliente, self.barbero, self.servicio, self.manana, time(10, 0))
        crear_cita(self.cliente, self.barbero, self.servicio, self.manana, time(11, 0))
        primera.estado = Cita.Estado.CANCELADA
        primera.save()
        crear_cita(self.cliente, self.barbero, self.servicio, self.manana, time(12, 0))
        self.assertEqual(Cita.objects.exclude(estado=Cita.Estado.CANCELADA).count(), 2)

    def test_limite_se_muestra_en_la_web(self):
        crear_cita(self.cliente, self.barbero, self.servicio, self.manana, time(10, 0))
        crear_cita(self.cliente, self.barbero, self.servicio, self.manana, time(11, 0))
        self.client.force_login(self.cliente)
        r = self.client.post(reverse("reservas:agendar"), {
            "servicio": self.servicio.pk, "barbero": self.barbero.pk,
            "fecha": self.manana.isoformat(), "hora": "12:00",
        })
        self.assertContains(r, "máximo permitido")
        self.assertEqual(Cita.objects.count(), 2)

    def _cita_en(self, minutos):
        inicio = ahora_local().replace(second=0, microsecond=0) + timedelta(minutes=minutos)
        return Cita.objects.create(
            cliente=self.cliente, barbero=self.barbero, servicio=self.servicio,
            fecha=inicio.date(), hora_inicio=inicio.time(),
            hora_fin=(inicio + timedelta(minutes=self.servicio.duracion_minutos)).time(),
        )

    def test_cancela_con_anticipacion(self):
        cita = self._cita_en(24 * 60)
        self.client.force_login(self.cliente)
        self.client.post(reverse("reservas:cancelar_cita", args=[cita.pk]))
        cita.refresh_from_db()
        self.assertEqual(cita.estado, Cita.Estado.CANCELADA)

    def test_no_cancela_fuera_de_plazo(self):
        cita = self._cita_en(60)
        self.client.force_login(self.cliente)
        r = self.client.post(reverse("reservas:cancelar_cita", args=[cita.pk]), follow=True)
        cita.refresh_from_db()
        self.assertEqual(cita.estado, Cita.Estado.PENDIENTE)
        self.assertContains(r, "comunícate con la barbería")


class InasistenciaTests(BaseDatos):
    def _cita_pasada(self):
        inicio = ahora_local().replace(second=0, microsecond=0) - timedelta(hours=3)
        return Cita.objects.create(
            cliente=self.cliente, barbero=self.barbero, servicio=self.servicio,
            fecha=inicio.date(), hora_inicio=inicio.time(),
            hora_fin=(inicio + timedelta(minutes=30)).time(), estado=Cita.Estado.CONFIRMADA,
        )

    def test_no_se_marca_antes_de_la_hora(self):
        cita = crear_cita(self.cliente, self.barbero, self.servicio, self.manana, time(10, 0))
        self.client.force_login(self.barbero.usuario)
        self.client.post(reverse("reservas:cambiar_estado", args=[cita.pk]), {"estado": "NO_ASISTIO"})
        cita.refresh_from_db()
        self.assertEqual(cita.estado, Cita.Estado.PENDIENTE)

    def test_barbero_marca_no_asistio_y_ve_el_aviso(self):
        cita = self._cita_pasada()
        self.client.force_login(self.barbero.usuario)
        self.client.post(reverse("reservas:cambiar_estado", args=[cita.pk]), {"estado": "NO_ASISTIO"})
        cita.refresh_from_db()
        self.assertEqual(cita.estado, Cita.Estado.NO_ASISTIO)

        nueva = crear_cita(self.cliente, self.barbero, self.servicio, self.manana, time(10, 0))
        r = self.client.get(reverse("reservas:cita_detalle", args=[nueva.pk]))
        self.assertContains(r, "1 inasistencia")
        r = self.client.get(reverse("reservas:agenda_barbero"), {"fecha": self.manana.isoformat()})
        self.assertContains(r, "1 inasistencia")

    def test_admin_ve_lista_de_inasistencias(self):
        cita = self._cita_pasada()
        cita.estado = Cita.Estado.NO_ASISTIO
        cita.save()
        self.client.force_login(self.admin)
        r = self.client.get(reverse("reservas:panel_inasistencias"))
        self.assertContains(r, self.cliente.email)
        self.client.force_login(self.cliente)
        r = self.client.get(reverse("reservas:panel_inasistencias"))
        self.assertEqual(r.status_code, 302)


class PaginasErrorTests(TestCase):
    def test_pagina_404_propia(self):
        r = self.client.get("/esta-pagina-no-existe/")
        self.assertEqual(r.status_code, 404)
        self.assertContains(r, "Página no encontrada", status_code=404)

    def test_plantilla_500_se_renderiza(self):
        self.assertIn("Algo salió mal", render_to_string("500.html"))
