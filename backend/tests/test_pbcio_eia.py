import httpx

from app.data_providers.pbcio.eia import EiaSpotProvider


def test_eia_keeps_negative_spot_prices_and_does_not_fill_nonrelease_dates():
    page = '''<html><title>Cushing, OK WTI Spot Price FOB (Dollars per Barrel)</title>
    <table><tr><th>Week Of</th><th>Mon</th><th>Tue</th><th>Wed</th><th>Thu</th><th>Fri</th></tr>
    <tr><td>2020 Apr-20 to Apr-24</td><td>-37.63</td><td>8.14</td><td></td><td>16.50</td><td>17.00</td></tr>
    <tr><td>2008 Dec-29 to Jan- 2</td><td></td><td></td><td>44.61</td><td></td><td>46.17</td></tr>
    </table></html>'''
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, text=page))) as client:
        provider = EiaSpotProvider({'min_interval': 0}, client=client)
        result = provider.fetch('series', {'symbol': 'DCOILWTICO', 'start_date': '2008-12-29', 'end_date': '2020-04-23'})
    assert [(row['date'], row['value']) for row in result.rows] == [
        ('2008-12-31', 44.61), ('2009-01-02', 46.17),
        ('2020-04-20', -37.63), ('2020-04-21', 8.14), ('2020-04-23', 16.50),
    ]
    assert all(row['unit']=='USD/barrel' and row['price_basis']=='spot' for row in result.rows)
