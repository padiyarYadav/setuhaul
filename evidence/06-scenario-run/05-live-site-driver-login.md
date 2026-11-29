# Driver sign-in on the live demo

Driver sign-in on the live demo: the code is shown on screen because there is no real SMS.

![Driver login with the demo code toast](../screenshots/driver-login-code-toast.jpg)

The phone number is a synthetic number from the supplied seed data; the code is a one-time demo code valid 5 minutes (it was already expired when this was committed). The toast only appears when the demo flag `SETUHAUL_DEMO_SMS=on` is set on the server; with it off, the code is not returned at all. This is a demo shortcut and a known risk: with it on, anyone who knows a driver's phone number can sign in as that driver (see `docs/security-and-data-handling.md`).
