/* Fixed Lightbend Config 1.4.3 boundary. No ambient includes or resolution.
 * The syntax tree is extracted from the pinned parser, not parsed again.
 */
import com.typesafe.config.*;
import com.typesafe.config.parser.*;
import java.io.*;
import java.lang.reflect.*;
import java.net.URL;
import java.util.*;
import java.util.regex.Pattern;

class StandardHocon {
    static class MissingContext extends RuntimeException {}
    static class UnprovedValue extends RuntimeException {}
    static class NoIncludes implements ConfigIncluder, ConfigIncluderFile, ConfigIncluderURL, ConfigIncluderClasspath {
        public ConfigIncluder withFallback(ConfigIncluder fallback) { return this; }
        public ConfigObject include(ConfigIncludeContext c, String n) { throw new MissingContext(); }
        public ConfigObject includeFile(ConfigIncludeContext c, File n) { throw new MissingContext(); }
        public ConfigObject includeURL(ConfigIncludeContext c, URL n) { throw new MissingContext(); }
        public ConfigObject includeResources(ConfigIncludeContext c, String n) { throw new MissingContext(); }
    }
    // Escape UTF-16 code units, including lone surrogates, before crossing the
    // Java/Python transport. No ambient default charset or locale is involved.
    static String quote(String s) {
        StringBuilder b = new StringBuilder("\"");
        for (int i=0;i<s.length();i++) {
            char c=s.charAt(i);
            if(c=='"'||c=='\\') b.append('\\').append(c);
            else if(c<32||c>126) b.append(String.format(Locale.ROOT,"\\u%04x",(int)c));
            else b.append(c);
        }
        return b.append('"').toString();
    }
    static Object method(Object o,String name) throws ReflectiveOperationException {
        for(Class<?> c=o.getClass();c!=null;c=c.getSuperclass()) {
            try {Method m=c.getDeclaredMethod(name);m.setAccessible(true);return m.invoke(o);}
            catch(NoSuchMethodException e) { }
        }
        throw new NoSuchMethodException(name);
    }
    static Object field(Object o,String name) throws ReflectiveOperationException {
        Field f=o.getClass().getDeclaredField(name);f.setAccessible(true);return f.get(o);
    }
    static String array(List<String> items) {return "["+String.join(",",items)+"]";}
    static String path(Object p) throws ReflectiveOperationException {
        List<String> parts=new ArrayList<>();
        while(p!=null){parts.add(quote((String)method(p,"first")));p=method(p,"remainder");}
        return array(parts);
    }
    static final Pattern NUMBER=Pattern.compile("-?[0-9]+(?:\\.[0-9]+)?(?:[eE][+-]?[0-9]+)?");
    static String syntax(Object node) throws ReflectiveOperationException {
        String cls=node.getClass().getSimpleName();
        if(cls.equals("ConfigNodeRoot"))return syntax(method(node,"value"));
        if(cls.equals("ConfigNodeField")) {
            Object p=method(method(node,"path"),"value");
            Object sep=method(node,"separator");
            return "{\"kind\":\"field\",\"path\":"+path(p)+",\"separator\":"+quote(sep==null?"object":sep.toString())+",\"value\":"+syntax(method(node,"value"))+"}";
        }
        if(cls.equals("ConfigNodeInclude"))throw new MissingContext();
        if(cls.equals("ConfigNodeObject")||cls.equals("ConfigNodeArray")||cls.equals("ConfigNodeConcatenation")) {
            List<String> items=new ArrayList<>();
            for(Object child:(Collection<?>)method(node,"children")) {
                String name=child.getClass().getSimpleName();
                if(!name.equals("ConfigNodeComment")&&!name.equals("ConfigNodeSingleToken"))items.add(syntax(child));
            }
            String kind=cls.equals("ConfigNodeObject")?"object":cls.equals("ConfigNodeArray")?"array":"concatenation";
            return "{\"kind\":"+quote(kind)+",\"children\":"+array(items)+"}";
        }
        String raw=((ConfigNode)node).render();
        if(cls.equals("ConfigNodeSimpleValue")) {
            // The reference implementation tokenizes out-of-range integers as
            // unquoted strings. Do not lose the mathematical numeric type.
            if(NUMBER.matcher(raw).matches()) {
                Object v=method(node,"value");
                if(!(v instanceof ConfigValue)||((ConfigValue)v).valueType()!=ConfigValueType.NUMBER)throw new UnprovedValue();
            }
        } else if(!cls.equals("ConfigNodeSubstitution"))throw new IllegalStateException("unknown pinned syntax node: "+cls);
        return "{\"kind\":"+quote(cls.equals("ConfigNodeSubstitution")?"substitution":"scalar")+",\"text\":"+quote(raw)+"}";
    }
    static String exact(ConfigValue v) throws ReflectiveOperationException {
        switch(v.valueType()) {
            case OBJECT: {
                List<String> fields=new ArrayList<>();
                for(var e:((ConfigObject)v).entrySet())fields.add(quote(e.getKey())+":"+exact(e.getValue()));
                return "{"+String.join(",",fields)+"}";
            }
            case LIST: {List<String> items=new ArrayList<>();for(ConfigValue x:(ConfigList)v)items.add(exact(x));return array(items);}
            case STRING:return quote((String)v.unwrapped());
            case NUMBER: {
                String raw=(String)method(v,"transformToString");
                if(!NUMBER.matcher(raw).matches())throw new UnprovedValue();
                try {return new java.math.BigDecimal(raw).toString();}
                catch(NumberFormatException e){throw new UnprovedValue();}
            }
            case NULL:return "null";
            case BOOLEAN:return v.unwrapped().toString();
            default:throw new IllegalStateException("unknown pinned config value");
        }
    }
    static String status(String s) {return "{\"kind\":"+quote(s)+"}";}
    public static void main(String[] args) throws Exception {
        byte[] bytes=Base64.getDecoder().decode(System.in.readAllBytes());
        if(bytes.length%2!=0)throw new IllegalArgumentException("bad UTF16 input");
        char[] units=new char[bytes.length/2];
        for(int i=0;i<units.length;i++)units[i]=(char)(((bytes[2*i]&255)<<8)|(bytes[2*i+1]&255));
        String input=new String(units);
        ConfigParseOptions options=ConfigParseOptions.defaults().setSyntax(ConfigSyntax.CONF).setIncluder(new NoIncludes()).setAllowMissing(false);
        try {
            ConfigDocument doc=ConfigDocumentFactory.parseString(input,options);
            String tree=syntax(field(doc,"configNodeTree"));
            Config value=ConfigFactory.parseString(input,options).resolve(ConfigResolveOptions.noSystem());
            System.out.print("{\"kind\":\"ok\",\"value\":"+exact(value.root())+",\"syntax\":"+tree+"}");
        } catch(MissingContext|ConfigException.UnresolvedSubstitution e){System.out.print(status("context-required"));}
          catch(UnprovedValue e){System.out.print(status("unproved"));}
          catch(ConfigException.Parse|ConfigException.WrongType e){System.out.print(status("invalid"));}
    }
}
