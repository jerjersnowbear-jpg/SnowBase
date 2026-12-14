"""Interactive startup without putting the password in shell history."""
import getpass, os, sys
import snowbase
if not os.environ.get('EDF_ADMIN_PASSWORD'):
    password=getpass.getpass('Create/enter SnowBase administrator password (16+ characters): ')
    if len(password)<16: raise SystemExit('Password must be at least 16 characters.')
    os.environ['EDF_ADMIN_PASSWORD']=password
sys.argv=[sys.argv[0],'serve',*sys.argv[1:]]
snowbase.main()
