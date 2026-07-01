const BOOKING_URL_LABELS = {
  google_flights: 'Google 航班',
  skyscanner: 'Skyscanner',
  skyscanner_deeplink: 'Skyscanner',
  kiwi_deeplink: 'Kiwi.com',
  trip_com: 'Trip.com',
  google_hotels: 'Google 訂房',
  booking_com: 'Booking.com',
  agoda: 'Agoda',
}

export function bookingUrlEntries(urls) {
  if (!urls || typeof urls !== 'object') return []
  return Object.entries(urls).map(([k, href]) => ({
    key: k,
    href: String(href),
    label: BOOKING_URL_LABELS[k] || k,
  }))
}
