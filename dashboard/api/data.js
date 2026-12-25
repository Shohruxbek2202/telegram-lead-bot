// Bot API'ga proxy — token brauzerga chiqmaydi.
export default async function handler(req, res) {
  const r = await fetch(`${process.env.BOT_API_URL}/api/data`, {
    headers: { Authorization: `Bearer ${process.env.BOT_API_TOKEN}` },
  });
  res.setHeader('Cache-Control', 'no-store');
  res.status(r.status).setHeader('Content-Type', 'application/json').send(await r.text());
}
