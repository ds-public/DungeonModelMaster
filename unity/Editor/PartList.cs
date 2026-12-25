using System ;
using System.IO ;

using UnityEngine ;


namespace DungeonModelMaster
{
	/// <summary>書き出された一覧 parts.json。使わない項目は読み飛ばす。</summary>
	[Serializable]
	public sealed class PartList
	{
		public const int Version = 1 ;

		// JsonUtility で読むため、名前は JSON の項目に合わせる
		public string		type ;
		public int			formatVersion ;
		public string		set ;
		public Surface[]	materials ;
		public Part[]		parts ;

		[Serializable]
		public class Image
		{
			public string id ;
			public string color ;
			public string normal ;
		}

		[Serializable]
		public sealed class Surface : Image
		{
			public Image[] variants ;
		}

		[Serializable]
		public sealed class Part
		{
			public string		id ;
			public string		kind ;
			public string		mesh ;
			public string[]		materials ;
			public Node[]		assembly ;
			public Action[]		animations ;

			public bool IsAssembly => string.IsNullOrEmpty( mesh ) ;
		}

		[Serializable]
		public sealed class Node
		{
			public string	node ;
			public string	part ;
			public float[]	position ;
			public float[]	rotation ;
		}

		[Serializable]
		public sealed class Action
		{
			public string name ;
			public string file ;

			/// <summary>ファイル名から .anim.json を除いたもの。</summary>
			public string FileName => file.Substring( file.LastIndexOf( '/' ) + 1 ).Split( '.' )[ 0 ] ;
		}

		//-----------------------------------------------------------

		public static PartList Load( string root )
		{
			string path = $"{root}/parts.json" ;

			if( File.Exists( path ) == false )
			{
				throw new FileNotFoundException( $"一覧がありません: {path}" ) ;
			}

			var list = JsonUtility.FromJson<PartList>( File.ReadAllText( path ) ) ;

			if( list.type != "dungeonPartList" || list.formatVersion != Version )
			{
				throw new NotSupportedException( $"対応していない一覧です: {path}（type {list.type}、版 {list.formatVersion}）" ) ;
			}

			// 一覧の誤りで、設定したフォルダの外に書き込まないようにする
			foreach( Surface surface in list.materials )
			{
				CheckImage( surface ) ;
				Array.ForEach( surface.variants ?? Array.Empty<Image>(), CheckImage ) ;
			}

			foreach( Part part in list.parts )
			{
				CheckName( part.id ) ;

				if( part.IsAssembly == false )
				{
					CheckPath( part.mesh ) ;
				}

				foreach( Action action in part.animations ?? Array.Empty<Action>() )
				{
					CheckName( action.name ) ;
					CheckPath( action.file ) ;
				}
			}

			return list ;
		}

		public Part Find( string id )
		{
			return Array.Find( parts, _ => _.id == id ) ?? throw new InvalidDataException( $"一覧にないパーツです: {id}" ) ;
		}

		/// <summary>パーツの種類のフォルダ（例: Models/Door）。組み立てパーツは、最初の部品と同じ場所に置く。</summary>
		public string GetFolder( Part part )
		{
			return GetFolder( part.IsAssembly ? Find( part.assembly[ 0 ].part ).mesh : part.mesh ) ;
		}

		/// <summary>Models/{種類}/{用途}/{ファイル} から Models/{種類} を取り出す。</summary>
		public static string GetFolder( string path )
		{
			string[] names = path.Split( '/' ) ;
			return $"{names[ 0 ]}/{names[ 1 ]}" ;
		}

		private static void CheckImage( Image image )
		{
			CheckName( image.id ) ;
			CheckPath( image.color ) ;
			CheckPath( image.normal ) ;
		}

		private static void CheckName( string name )
		{
			if( string.IsNullOrEmpty( name ) || name.IndexOfAny( new[]{ '/', '\\', ':', '.' } ) >= 0 )
			{
				throw new InvalidDataException( $"名前が正しくありません: {name}" ) ;
			}
		}

		private static void CheckPath( string path )
		{
			string[] names = ( path ?? "" ).Split( '/' ) ;

			if( names.Length != 4 || names[ 0 ] != "Models" || path.IndexOfAny( new[]{ '\\', ':' } ) >= 0 || Array.Exists( names, _ => _ == "" || _ == "." || _ == ".." ) )
			{
				throw new InvalidDataException( $"ファイルの場所が正しくありません: {path}" ) ;
			}
		}
	}
}
