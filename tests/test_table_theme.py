"""Exercise both desktop palettes without initializing a window or reading backups."""
import sys,unittest
from unittest.mock import Mock,patch
import dashboard

def luminance(rgb):
    levels=[int(rgb[i:i+2],16)/255 for i in (1,3,5)]
    linear=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in levels]
    return sum(w*v for w,v in zip((.2126,.7152,.0722),linear))

class TableTheme(unittest.TestCase):
    def test_rows_field_stripes_selection_and_disabled_contrast(self):
        for dark in (True,False):
            with self.subTest(dark=dark):
                tk,window,skin,art=Mock(),Mock(),Mock(),Mock()
                art.png.return_value=b''
                tk.ttk.Style.return_value=skin
                tk.font.nametofont.return_value.actual.side_effect=['system',12]
                skin.theme_names.return_value=['clam']
                window.winfo_rgb.side_effect=[(65535,)*3,(0,)*3][::1 if dark else -1]
                with patch.dict(sys.modules,tkinter=tk):paper=dashboard.theme(window,art)
                values={call.args[0]:call.kwargs for call in skin.configure.call_args_list}
                states={call.args[0]:call.kwargs for call in skin.map.call_args_list}
                table=values['Treeview']
                colors=states['Treeview']
                for key in ('background','fieldbackground','stripedbackground'):
                    self.assertEqual(table[key],paper)
                for state in ('normal','selected','background','disabled'):
                    bg,fg=[dict(colors[k]).get(state,table[k]) for k in ('background','foreground')]
                    if state in ('selected','background'):
                        low,high=sorted(map(luminance,(bg,paper)))
                        self.assertGreaterEqual((high+.05)/(low+.05),3)
                    low,high=sorted(map(luminance,(bg,fg)))
                    self.assertGreaterEqual((high+.05)/(low+.05),4.5)
