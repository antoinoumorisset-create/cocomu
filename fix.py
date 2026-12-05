p="webserver.py"
s=open(p).read()
s=s.replace('        html = f"""<!DOCTYPE html>', '        html = """<!DOCTYPE html>')
s=s.replace('const CSRF_TOKEN = "{csrf_token}";', 'const CSRF_TOKEN = "__CSRF__";')
s=s.replace('<p>Connecté en tant que <strong>{username}</strong></p>', '<p>Connecté en tant que <strong>__USER__</strong></p>')
s=s.replace('{{', '{').replace('}}', '}')
s=s.replace('        return web.Response(text=html, content_type="text/html")',
            '        html = html.replace("__CSRF__", csrf_token).replace("__USER__", username)\n        return web.Response(text=html, content_type="text/html")')
open(p,"w",encoding="utf-8").write(s)
print("done")
